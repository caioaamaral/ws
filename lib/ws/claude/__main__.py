"""`python -m ws.claude <args>`: ws claude without the ws dispatcher, the bare command the smoke check compares
`ws claude peers --hook` with."""
import sys

from .. import console
from ..context import Context
from .cli import main

context = Context.from_environ()
console.setup('claude', environ=context.environ)
sys.exit(main(context, sys.argv[1:]))
