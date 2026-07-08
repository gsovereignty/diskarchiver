"""The OPTIONAL, DE-SCOPABLE vision slice (Phase 3 / M2, D3-08).

Two capabilities, engineered as a single separable slice so the pilot can drop
them wholesale if the OR-5 cost/benefit is poor (D3-08):

  * :mod:`.thumbnails` — FR-S10 thumbnail sidecars generated from CAS bytes into
    the destination (never a source drive), setting ``objects.thumb``;
  * :mod:`.classify` — FR-C6 coarse vision routing of EXIF-less images over those
    thumbnails through the SAME NFR-11 ``llm`` :class:`Provider` (localhost-only),
    gated by the ``vision`` capability probe.

Both are inert unless ``[vision].enabled`` is turned on in config (default off);
with it off, the rest of Phase 3 runs unchanged. The vision model is reached
ONLY through :func:`diskarchiver.llm.get_provider` (the local-only host guard),
so this slice introduces no new network egress path (DD-12/V9/T-3-02). No vision
model is installed or verified by this code — a real live vision run is deferred
to a manual, offline, human-verified user step (see ``deferred-items.md``).
"""
