# Orchestero build of Libredesk

Runs at https://support.orchestero.com (live chat of the Orchestero products). License: AGPL-3.0, as upstream; the
upstream LICENSE has no section-7 additional terms.

What we change: only embedded assets, so end users never see the upstream brand (widget loader iframe title and
launcher label, widget/admin titles and manifests, "Powered by" component, public web and e-mail templates, launcher
and favicon images) and the chat widget, which is built from branch `widget-media` of this repo (patches in
`widget/*.patch`: voice notes, photo compression, upload progress/retry/cancel, mic permission, no vendor name in the
frame; built output `widget/widget-dist-*.tar.gz`). The Go code is the upstream v2.10.0 release unchanged. `build.py` takes the upstream release
binary (sha256 pinned), applies `PATCHES` (each must match exactly) and the images, re-stuffs the assets and builds
the image `orchestero/libredesk:<version>`. It also embeds this Corresponding Source as
`/static/public/source/libredesk-<version>-source.tar.gz`, linked from `/static/public/licenses.html`.

Deployment (compose, config, backups, uploads guard, media worker): orchestero-platform `infra/libredesk`; this
directory is a copy of its `fork/` folder.

Public copy: https://github.com/orchestero/libredesk (read-only push mirror of git.orchestero.com/orchestero/libredesk,
branches `orchestero` and `widget-media`), linked from `/static/public/licenses.html` since build orch.5.
