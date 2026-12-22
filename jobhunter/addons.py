"""Your own job sources, kept in addons/ and out of Git.

An add-on is one Python file. It names a site in NAME and may have any of these:
  search(db, log)                               store openings with feeds.store()
  describe(url)                                 return the text of one posting
  run(job, docs, consent, before_submit=None)   like apply.run(); it sends only when before_submit is given
Check that a site's terms allow what your add-on does. Only put code here that you trust: it runs as you.
"""

import importlib.util
from functools import lru_cache

from jobhunter.paths import ROOT

FOLDER = ROOT / "addons"


@lru_cache(maxsize=1)
def loaded():
    """NAME -> module. A broken add-on is reported and left out."""
    found = {}
    for path in sorted(FOLDER.glob("[!_]*.py")) if FOLDER.is_dir() else []:
        try:
            spec = importlib.util.spec_from_file_location("addon_" + path.stem, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            found[module.NAME] = module
        except Exception as e:
            print(f"Add-on {path.name} was left out: {type(e).__name__}: {e}")
    return found


def with_form():
    return {name: module for name, module in loaded().items() if hasattr(module, "run")}
