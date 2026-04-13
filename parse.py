def _lines(text: str) -> list[str]:
    if not text:
        return []
    return [x.strip() for x in text.strip().splitlines() if x.strip()]

def is_task_message(text: str) -> bool:
    lines = _lines(text)
    if len(lines) < 2:
        return False

    # есть строка с "/"
    id_idx = next((i for i, line in enumerate(lines) if '/' in line), -1)
    if id_idx < 0:
        return False

    # после строки с "/" должен быть хотя бы один код
    return any('.' in line for line in lines[id_idx + 1:])

def extract_id_value(text: str) -> str | None:
    for line in _lines(text):
        if '/' in line:
            return line.split('/')[0].strip()
    return None

def extract_block_codes(text: str) -> list[str]:
    lines = _lines(text)

    id_idx = next((i for i, line in enumerate(lines) if '/' in line), -1)
    if id_idx < 0:
        return []

    codes: list[str] = []
    for line in lines[id_idx + 1:]:
        if '.' in line:
            codes.append(line)
    return codes
