"""Server-side Amplitude analytics. Every server event goes through this package:
context.py reads the browser's IDs, events.py builds events, outbox.py stores them in the
caller's transaction, and dispatcher.py sends them."""
