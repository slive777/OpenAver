import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWED = {'search', 'search_stream', 'enrich_single_endpoint', 'rescrape_preview_endpoint', 'fetch_samples_endpoint'}


def calls(source):
    found = []

    class Visitor(ast.NodeVisitor):
        owner = None

        def visit_FunctionDef(self, node):
            previous = self.owner
            self.owner = previous or node.name
            self.generic_visit(node)
            self.owner = previous

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Call(self, node):
            name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', None)
            found.append((name, self.owner))
            self.generic_visit(node)

    Visitor().visit(ast.parse(source))
    return found


def test_login_scope_callsites_whitelist():
    assert not any(name == 'call_with_login_scope' and owner not in ALLOWED for name, owner in calls('def search():\n call_with_login_scope(True, f)'))
    assert any(name == 'call_with_login_scope' and owner not in ALLOWED for name, owner in calls('def batch_search():\n call_with_login_scope(True, f)'))
    assert ('call_with_login_scope', 'search_stream') in calls('async def search_stream():\n def run_search():\n  call_with_login_scope(True, f)')
    for folder in ('core', 'web'):
        for path in (ROOT / folder).rglob('*.py'):
            relative = path.relative_to(ROOT).as_posix()
            for name, owner in calls(path.read_text(encoding='utf-8')):
                if name == 'call_with_login_scope':
                    assert owner in ALLOWED, (relative, owner)
                elif name == 'login_scope':
                    assert relative in {'web/routers/_manual_action.py', 'core/scrapers/javdb_auth.py'}
                elif name == 'probe_credential':
                    assert relative in {'core/scrapers/javdb.py', 'core/scrapers/javdb_auth.py'}
