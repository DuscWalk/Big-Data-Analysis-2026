"""Read only the single-line demo configuration; no third-party imports or shell evaluation."""
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit


SETTING = re.compile(r'''^\s*(?:export\s+)?(HARNESS_API_KEY|MODEL_URL_BACKUP|MODEL_API_KEY_BACKUP)\s*=\s*(.*)$''')
QUOTED = re.compile(r'''(["'])(.*?)\1\s*(?:#.*)?$''')


def get_settings(path):
    values = {}
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            match = SETTING.fullmatch(line)
            if not match:
                continue
            name, value = match.groups()
            if value.startswith(('"', "'")):
                quoted = QUOTED.fullmatch(value)
                if not quoted:
                    raise ValueError('unsupported quoted setting')
                value = quoted[2]
            else:
                value = re.split(r'\s+#', value, maxsplit=1)[0]
            values[name] = value.strip()
    return values


def configured_key(path):
    key = os.getenv('HARNESS_API_KEY', '').strip()
    if not key:
        values = get_settings(path)
        key = values.get('HARNESS_API_KEY', '')
        if not key:
            endpoint = urlsplit(values.get('MODEL_URL_BACKUP', ''))
            if (endpoint.scheme == 'https' and endpoint.hostname == 'www.aidjapi.top'
                    and endpoint.username is None and endpoint.password is None and endpoint.port in (None, 443)):
                key = values.get('MODEL_API_KEY_BACKUP', '')
    if not key or len(key) >= 4096 or not key.isascii() or not key.isprintable() or ' ' in key or '${' in key:
        raise ValueError('missing or invalid model setting')
    return key


if __name__ == '__main__':
    if sys.stdout.isatty():
        sys.exit('Use the SSH demo launcher.')
    try:
        value = configured_key(Path(__file__).resolve().parents[2] / '.env')
    except (OSError, ValueError):
        sys.exit('WSL: 请检查项目 .env 的 HARNESS_API_KEY 或对应模型服务的备用配置。')
    sys.stdout.write(value + '\n')
