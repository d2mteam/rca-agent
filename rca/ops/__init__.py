"""Live operations on a self-run test system: read-only checks of the running containers and a few bounded fixes.

An agent investigating a live incident reaches the system only through this package: every check and every change
goes through the docker CLI, limited to the containers of one compose project, and never to the services run beside
the system (its collector, its load generator).
"""
