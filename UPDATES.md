# Resonance updates

Resonance asks GitHub for a new release one minute after it starts, then every 6 hours. Change that in **Settings → Software updates**: enter the hours between checks, or 0 to turn automatic checks off. **Check now** looks straight away. GitHub sees your internet address, as with any web request, and nothing about you or your agents is sent.

A new version shows as a notice on Overview and a 1 beside **Settings**. You can also ask your overseer whether an update is out. It can look, and only you can install.

## Installing

Select **Install** in **Settings → Software updates**. The Resonance helper, which already runs on your computer, does the rest:

1. It downloads the release and its signature from this repository.
2. It checks the signature with the publisher's public key that came with your version (`publisher.pem`), in a throwaway container without network access. A changed file, another repository or an older version is refused.
3. It copies the files it will replace to a `genesis-backup-…` folder beside your Resonance folder, then rebuilds and restarts Resonance.

Agents, chats, keys and settings are kept. If the new version does not start, the helper puts the earlier files back and starts them. It cannot undo changes a new version made to stored data, so back up first if your data matters.

The app itself has no access to Docker. It can only ask the helper for a newer signed release.

### When there is no Install button

- **The helper is not running.** Run Start Resonance on Windows, or `python3 engine_host.py start` on Linux.
- **You cloned the repository.** Run `git pull`, then start Resonance again.
- **The release is not signed, or your version has no update key.** Download the new version from the [releases page](https://github.com/NemoNobody42/resonance/releases), extract it over your Resonance folder and start it again. On Linux, keep your `.env`, `.keys` and `.password` files.

## Publishing a release

For the maintainer. Make the signing key once, with the `cryptography` package installed:

```sh
python update_host.py keygen
```

It asks for a password, writes the private key to `~/.genesis-release/signing_key.pem` and the public key to `publisher.pem`. Commit only `publisher.pem`. Back up the private key and never share it. If it is lost, installed copies need one manual update that carries a new public key.

For each release, set `VERSION` in `update_host.py`, commit, then:

```sh
python release.py
python update_host.py sign
```

Attach everything for that version in `dist/` to a GitHub release tagged `vX.Y.Z`. Installed copies need both `genesis-X.Y.Z-linux.tar.gz` and its `.sig`. That archive updates Windows too. The signature covers the repository, tag and file, so do not change a file after signing.
