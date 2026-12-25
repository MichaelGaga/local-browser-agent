"""Local Browser Agent: a small local model (Fara1.5) that drives a browser for you."""

from .about import APP_NAME, VERSION  # noqa: F401

# Loaded whole, before Qt or any second thread. The agent's code needs it, and if anything touches
# it while it's half loaded (Qt looks at every library as it loads) it raises "cannot import name
# 'import_string'", and the browser didn't open.
import pydantic.types  # noqa: E402,F401
