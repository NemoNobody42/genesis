# Genesis updates

Open **Settings → Updates**. The default public GitHub repository is `NemoNobody42/genesis`. Use **Check for updates** to save the repository and request the latest stable release. GitHub receives a request for the repository you enter. Genesis sends no account credentials or agent content. Release notes are unverified text. An empty repository has no update available.

## Enable installation on one host

Checking works without a helper. To install, the computer running Docker needs Python 3.10+, the cryptography package and a trusted publisher Ed25519 public key in PEM format. Get the key directly from the publisher and verify it through a separate trusted channel. Keep it outside the installation directory. If no verified key is available, leave installation disabled.

Run the following from a dedicated, writable Genesis installation folder as the same user who normally launches Genesis. The parent directory must also be writable. Only trusted users should have write access. Avoid using a development checkout because an update will replace local changes.

Linux example with the public key saved as ~/genesis-publisher.pem

```sh
python3 -m venv ~/.genesis-updater
~/.genesis-updater/bin/python -m pip install cryptography
~/.genesis-updater/bin/python update_host.py watch --repo NemoNobody42/genesis --key ~/genesis-publisher.pem
```

Windows PowerShell example with the public key in your user profile

```powershell
py -3 -m venv "$HOME\.genesis-updater"
& "$HOME\.genesis-updater\Scripts\python.exe" -m pip install cryptography
& "$HOME\.genesis-updater\Scripts\python.exe" update_host.py watch --repo NemoNobody42/genesis --key "$HOME\genesis-publisher.pem"
```

Leave one helper running per installation. The last line starts it again whenever needed. It polls the Genesis console through Docker Compose every 15 seconds. The console never receives a Docker socket or the signing key. Changing the repository in the UI cannot change the host pin.

1. Back up your configuration, keys and persistent Docker volumes. Choose **Refresh status** and **Check for updates**. The repository spelling and case must match the helper exactly.
2. Review the release, then select **Verify and install** and confirm. An approval must be picked up within five minutes. Checks expire after an hour.
3. The helper downloads the requested archive and signature from GitHub. It verifies the signature against the host key, checks the version, stages files, backs up replaced source files in a sibling `genesis-backup-*` directory and runs the existing installer. Windows uses `windows_launcher.py quiet`. Linux uses `install.sh`. Both rebuild locally and check console availability. Genesis may be temporarily unreachable. Watch progress in the host terminal.
4. Sign in again and verify the installed version. The helper exits after a successful install. Restart it with the last command above to enable the next update. Stop an idle helper with Ctrl+C.

If the installer reports failure the helper attempts to restore replaced source files, remove newly added files and launch the old version. This cannot undo database migrations, generated configuration changes, external dependencies or an interrupted power supply. If recovery fails, stop the helper, restore your trusted previous installer and backup, and start Genesis as usual. Old files absent from a new package are retained. Use a clean install for releases requiring file removal or incompatible migrations.

## Publishing a release

Only the maintainer needs a private key. Generate an encrypted Ed25519 key once on a trusted signing machine. Store it outside the repository. Distribute the public PEM independently to operators.

```sh
openssl genpkey -algorithm Ed25519 -aes-256-cbc -out ~/genesis-signing.pem
openssl pkey -in ~/genesis-signing.pem -pubout -out ~/genesis-publisher.pem
```

Set VERSION in update_host.py. The packaging script imports it. Review the source and package contents. Example for version 0.4.0 with cryptography installed

```sh
python3 release.py
python3 update_host.py sign --repo NemoNobody42/genesis --tag v0.4.0 --key ~/genesis-signing.pem
```

Attach both `dist/genesis-0.4.0-linux.tar.gz` and `dist/genesis-0.4.0-linux.tar.gz.sig` to the matching public GitHub release. The Linux-named source archive includes both launchers and is used on both platforms. The signature covers the exact repository, tag and SHA-256 digest. Keep tags immutable. Only stable X.Y.Z or vX.Y.Z tags newer than the installed version are eligible. Never upload a private key. To rotate the public key, operators must explicitly replace their local PEM and restart the helper.
