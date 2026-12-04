"""Local-only candidate/CV configuration; never reads browser state or remote URLs."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = Path(os.environ.get('CAREER_AGENT_CONFIG', ROOT / 'config.json')).expanduser().resolve()


def load_config():
    if not CONFIG_PATH.exists():
        return {}
    value = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('config.json must be an object')
    return value


CONFIG = load_config()
CANDIDATE = CONFIG.get('candidate', {})


def local_path(value):
    path = Path(value).expanduser()
    return path if path.is_absolute() else CONFIG_PATH.parent / path


RESUMES = {code: local_path(CONFIG.get('resumes', {}).get(code, {}).get('pdf', 'resumes/%s.pdf' % code))
           for code in ('bn', 'fr', 'pr', 'ai')}


def review_context():
    return ('Use the candidate goals and CV sources below. Do not invent missing qualifications or preferences.\n'
            + json.dumps({'candidate': CANDIDATE, 'resumes': {
                code: {**CONFIG.get('resumes', {}).get(code, {}), 'pdf': str(path),
                       'source': str(local_path(CONFIG['resumes'][code]['source'])) if CONFIG['resumes'][code].get('source') else None}
                for code, path in RESUMES.items() if code in CONFIG.get('resumes', {})}}, ensure_ascii=False, indent=2) + '\n')
