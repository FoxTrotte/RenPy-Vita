# Releasing RenPy-Vita

A release is a tag on the `public` branch, and a GitHub release with two
files: `RenPyVita.vpk` and `RenPy-Vita-<version>-source.tar`, the complete
source the GPL requires (D-075).

1. The VPK to release has passed on a physical Vita (TEST_REPORT), and
   master is committed.
2. Version: `RENPYVITA_VERSION` and the `VERSION` of `vita_create_vpk` in
   `CMakeLists.txt` (0.1.0 / 00.01 for the first release).
3. Rebuild the VPK from a clean tree and compare it with the device-tested
   one file by file; any difference beyond documentation is a new device
   test.
4. Snapshot master onto `public` (`git commit-tree 'master^{tree}' -p
   public`, then `git update-ref refs/heads/public <commit>`), and tag that
   commit `vX.Y.Z` (annotated).
5. Source archive, from the tag:

   ```bash
   python3 tools/make_source_bundle.py --tag vX.Y.Z --out <dir>
   ```

   It needs `build-cpython/` as the VPK was built from it, the VitaSDK
   install the VPK was linked with, and network access for the vdpm
   packages' sources (each checked against its recipe's sha256sums).
6. `git push` (sends `public` to GitHub's `main`), `git push origin
   vX.Y.Z`, then create the GitHub release with both files attached, and
   their sha256 in the notes.
