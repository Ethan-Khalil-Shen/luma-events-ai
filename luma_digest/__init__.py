"""Luma Events AI: a digest of one city's AI events on Luma (London by default).

Collects public Luma listings, adds event details and, in London, TfL journey times,
classifies AI relevance and registration state, scores events against the
user's goals, picks non-overlapping highlights and writes a standard JSON,
a list of events still needing AI-written text, page data for the card
template and a local HTML page.

Standard library only; Python 3.9+. Never signs in, registers or pays.
"""

__version__ = "1.0.0"
SCHEMA = "luma-digest/1"
