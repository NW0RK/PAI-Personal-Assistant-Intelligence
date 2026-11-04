"""Turn common Markdown presentation into text for speech synthesis only."""
import html
import re


def spoken_text(text):
    protected = []

    def protect(value):
        protected.append(value)
        return f'\x00{len(protected) - 1}\x00'

    # Escaped punctuation is literal. Inline code keeps its content verbatim.
    text = re.sub(r'\\([\\`*_{}\[\]()#+.!>~\-])', lambda m: protect(m[1]), text)
    text = re.sub(r'(?m)^\s*(?:`{3,}|~{3,})[^\n]*$', '', text)
    text = re.sub(r'(`+)(.+?)\1', lambda m: protect(m[2]), text)
    text = re.sub(r'(?m)^\s*\[[^\]]+\]:\s+\S+.*$', '', text)
    text = re.sub(r'(?m)^\s*(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$', '', text)
    text = re.sub(r'(?m)^\s{0,3}#{1,6}(?:\s+|$)', '', text)
    text = re.sub(r'(?m)^\s*(?:>\s*)+', '', text)
    text = re.sub(r'(?m)^\s*(?:[-+*]|\d+[.)])\s+(?:\[[ xX]\]\s+)?', '', text)
    # Speak link labels and image descriptions, rather than their destinations.
    text = re.sub(r'!?\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)', r'\1', text)
    text = re.sub(r'!?\[([^\]]+)\]\[[^\]]*\]', r'\1', text)
    text = re.sub(r'\[\^?\d+\]', '', text)
    text = re.sub(r'<(https?://[^>]+)>', r'\1', text)
    text = re.sub(r'</?(?:b|strong|i|em|u|s|del|span|p|br)\b[^>]*>', ' ', text, flags=re.I)
    # Delimiters may be split across streamed phrases; do not require a pair.
    # Intraword symbols and spaced arithmetic such as "2 * 3" stay literal.
    text = re.sub(r'(?<![\w*])\*{1,3}(?=\S)|(?<=\S)\*{1,3}(?![\w*])', '', text)
    text = re.sub(r'(?<![\w_])_{1,3}(?=\S)|(?<=\S)_{1,3}(?![\w_])', '', text)
    text = re.sub(r'~~(?=\S)|(?<=\S)~~', '', text)
    text = text.replace('`', '')
    text = html.unescape(text)
    text = re.sub(r'\x00(\d+)\x00', lambda m: protected[int(m[1])], text)
    return re.sub(r'\s+', ' ', text).strip()
