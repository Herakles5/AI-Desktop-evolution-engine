# AION Knowledge Hub (Git-synced)
Way 3: sync via GitHub (works without same Wi-Fi).

- Desktop writes verified packets to `desktop_outbox/`
- Android writes packets to `android_outbox/`
- Other agents write to `peers_outbox/`

Both sides pull/push this folder through the repo. Packets use schema `aion.knowledge.packet.v1`.
