import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from PIL import Image

from caption_rendering import CaptionPages, CaptionRenderer, CaptionVisibility
from desktop_app import Conversation
from desktop_helpers import markdown_conversation
import google_search
import live_gemma


def messages(text, *parts):
    return [{"role": "system", "content": live_gemma.SYSTEM_PROMPT},
            {"role": "user", "content": [{"type": "text", "text": text}, *parts]}]


class SearchTests(unittest.TestCase):
    def test_local_router_accepts_typed_and_direct_voice_and_omits_screenshots(self):
        screen = {"type": "image_url", "image_url": {"url": "file://screen.jpg"}}
        audio = {"type": "input_audio", "input_audio": {"url": "file://speech.wav"}}
        for turn, decision in (
            (messages("Show me a printer photo", screen), {"image": "printer", "web": "", "image_only": True}),
            (messages("", screen, audio), {"image": "printer", "web": "", "image_only": True}),
            (messages("Show a printer and explain how it works"), {"image": "printer", "web": "", "image_only": False}),
            (messages("What is the latest telescope news?"), {"image": "", "web": "latest telescope news", "image_only": False}),
            (messages("What is a printer?"), {"image": "", "web": "", "image_only": False}),
        ):
            reply = {"choices": [{"message": {"content": json.dumps(decision)}}]}
            with self.subTest(turn=turn), patch.object(google_search, "urlopen", return_value=io.BytesIO(json.dumps(reply).encode())) as local:
                queries, image_only = google_search.plan_search(turn, "http://local")
                self.assertEqual(queries, {kind: decision[kind] for kind in ("web", "image") if decision[kind]})
                self.assertEqual(image_only, decision["image_only"])
                payload = json.loads(local.call_args.args[0].data)
                self.assertNotIn("screen.jpg", str(payload))
                self.assertEqual("speech.wav" in str(payload), audio in turn[-1]["content"])
                self.assertFalse(payload["stream"])

    def test_worker_grounds_stream_and_delivers_sources_separately(self):
        connection = Mock()
        source = {"title": "Printer", "url": "https://example.org/printer"}
        with patch.object(google_search, "plan_search", return_value=({"web": "printer news"}, False)), \
                patch.object(google_search, "lookup", return_value=([dict(source, snippet="Example fact")], None, [source], [])), \
                patch.object(live_gemma, "chat_completion", return_value=("The answer.", "")) as completion:
            live_gemma.inference_worker(connection, "turn", messages("Latest printer news?"), None, (), "local", True)
        self.assertIn("Example fact", completion.call_args.args[0][0]["content"])
        connection.send.assert_called_with(("turn", "complete", dict(text="The answer.", image=None, sources=[source])))

    def test_no_query_does_not_contact_provider(self):
        with patch.object(google_search, "plan_search", return_value=({}, False)), \
                patch.object(google_search, "lookup") as lookup, \
                patch.object(live_gemma, "chat_completion", return_value=("Hi.", "")):
            live_gemma.inference_worker(Mock(), "turn", messages("Hello"), None, (), "local", True)
        lookup.assert_not_called()

    def test_picture_only_bypasses_answer_generation(self):
        source = dict(title="Printer", url="https://example.org/printer", image=True)
        for result, expected in (
            (([], b"jpeg", [source], []), dict(text="", image=b"jpeg", sources=[source])),
            (([], None, [], ["No preview available."]), "No preview available."),
        ):
            connection = Mock()
            with patch.object(google_search, "plan_search", return_value=({"image": "printer"}, True)), \
                    patch.object(google_search, "lookup", return_value=result), \
                    patch.object(live_gemma, "chat_completion") as completion:
                live_gemma.inference_worker(connection, "turn", messages("Show me a printer picture"), None, (), "local", True)
            completion.assert_not_called()
            connection.send.assert_called_with(("turn", "complete", expected))

    def test_image_retrieval_skips_broken_and_untrusted_thumbnails(self):
        base = {"link": "https://example.org/printer", "title": "Printer"}
        rows = [dict(base, thumbnail=url) for url in ("https://localhost/private", "https://serpapi.com/broken",
                                                      "https://encrypted-tbn0.gstatic.com/images?q=preview")]
        image = io.BytesIO()
        Image.new("RGB", (800, 600), "blue").save(image, "PNG")
        with patch.object(google_search, "read_url", side_effect=[json.dumps({"images_results": rows}).encode(),
                                                                  b"broken", image.getvalue()]) as fetch:
            _, preview, sources, notices = google_search.lookup({"image": "printer"}, "sample-key")
        url = fetch.call_args_list[0].args[0]
        self.assertEqual(parse_qs(urlsplit(url).query), dict(engine=["google_images"], q=["printer"],
                                                             safe=["active"], api_key=["sample-key"]))
        self.assertEqual(fetch.call_args_list[1].args[0], rows[1]["thumbnail"])
        self.assertNotIn("sample-key", fetch.call_args.args[0])
        self.assertEqual(Image.open(io.BytesIO(preview)).size, (640, 480))
        self.assertEqual(sources, [dict(title="Printer", url=base["link"], image=True)])
        self.assertFalse(notices)

    def test_search_failures_have_actionable_notices_without_secrets(self):
        with patch.object(google_search, "search") as search:
            self.assertIn("SERPAPI_API_KEY", google_search.lookup({"web": "printer"}, "")[3][0])
            search.assert_not_called()
            search.side_effect = HTTPError("https://serpapi.com/?api_key=secret", 429, "secret", {}, None)
            self.assertIn("limit", google_search.lookup({"web": "printer"}, "secret")[3][0])
            search.side_effect = URLError(TimeoutError("secret"))
            self.assertEqual(google_search.lookup({"web": "printer"}, "secret")[3], ["Google Search timed out."])
            search.side_effect = None
            search.return_value = {"images_results": []}
            self.assertIn("usable image", google_search.lookup({"image": "printer"}, "secret")[3][0])


class SearchDisplayTests(unittest.TestCase):
    def test_photo_preview_enlarges_small_images_and_fits_the_screen(self):
        photo = Image.new("RGB", (400, 200), "blue")
        desktop = CaptionRenderer((0, 0, 1920, 1040))
        layout = desktop.with_photo(photo, has_text=False)
        self.assertGreaterEqual(layout.photo.width, 1000)
        self.assertEqual(layout.photo.width, layout.photo.height * 2)
        self.assertEqual(layout.render("").width, layout.photo.width + 2 * layout.padding)

        small = CaptionRenderer((0, 0, 640, 360), pixels_per_point=2)
        portrait = small.with_photo(Image.new("RGB", (200, 400)), full_reply=True)
        self.assertGreater(portrait.photo.height, small.available_height // 2)
        for page in portrait.pages("A caption with several words. " * 12):
            frame = portrait.render(page)
            self.assertLessEqual(frame.width, small.available_width)
            self.assertLessEqual(frame.height, small.available_height)

    def test_cancelled_turn_cannot_publish_photo_and_clear_drops_sources(self):
        args = SimpleNamespace(device="", silence=1, threshold=.01, server_url="local", no_tts=True,
                               screen_sharing=False, google_search=True)
        overlay, job = Mock(), Mock()
        controller = live_gemma.LiveController(args, overlay, inference_factory=job)
        controller.mic = Mock()
        controller.state = "Paused"
        conversation = Conversation()
        controller.emit = lambda event, **fields: conversation.handle(dict(event=event, **fields))
        self.addCleanup(controller.close)
        source = dict(title="Printer", url="https://example.org/printer", image=True)
        result = dict(text="", image=b"jpeg", sources=[source])

        controller.start_text_turn("Show me a printer")
        cancelled = controller.active.id
        controller.control("cancel")
        job.return_value.close.assert_called_once()
        controller.start_text_turn("Show me a printer")
        controller.handle_event((cancelled, "complete", result))
        overlay.show_image.assert_not_called()
        speech = Mock(drained=True)
        controller.speech = speech
        completed = controller.active.id
        controller.handle_event((completed, "complete", result))
        overlay.show_image.assert_called_once_with(b"jpeg", "")
        speech.feed.assert_not_called()
        exported = markdown_conversation({completed: conversation.turns[completed]})
        self.assertIn("[Printer](<https://example.org/printer>)", exported)
        self.assertNotIn("No reply", exported)
        controller.control("clear")
        self.assertFalse(conversation.turns)

    def test_caption_pages_keep_photo_visible_when_hidden_and_restored(self):
        show, hide = Mock(), Mock()
        visibility = CaptionVisibility(show, hide)
        renderer = CaptionRenderer((0, 0, 800, 600))
        pages = CaptionPages(Mock(), renderer, visibility.display, visibility.withdraw)
        pages.photo = Image.new("RGB", (400, 200), "blue")
        pages.show("")
        visibility.toggle()
        pages.show("A printer.", full_reply=True)
        visibility.toggle()
        frame = show.call_args.args[0]
        self.assertEqual(frame.getpixel((frame.width // 2, renderer.padding + 1))[:3], (0, 0, 255))
        self.assertLessEqual(frame.height, renderer.available_height)
        pages.hide()
        visibility.clear()
        self.assertIsNone(pages.photo)
        self.assertIsNone(visibility.image)
