"""Strict mode: the planner never reads untrusted text, the reader never acts.

The design follows CaMeL (Debenedetti et al., "Defeating Prompt Injections by
Design", 2025). This is our own small implementation of the idea, not their code.
"""
