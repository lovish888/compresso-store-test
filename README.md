# Compresso Store package: test build

A **test** build of the Compresso Microsoft Store package (MSIX, version 1.1.1.0) and a Windows workflow that installs and checks it. Nothing here is the app's source code.

- **Package:** `package/` holds `Compresso_1.1.1_x64_store-test.msix` split into parts (GitHub's file limit is 100 MB); the workflow joins them (SHA-256 in `SHA256SUMS`).
- **Test:** Actions > *Test the Store package* > Run workflow. It installs the package with a throwaway test certificate, checks the version (1.1.1.0), runs the bundled ffmpeg and mediainfo, opens the app and compresses a small public test clip (Jellyfish, test-videos.co.uk) through its UI.

**Not for the Store or for users.** It was cross-compiled on Linux, has placeholder package identity, and is built without the production licensing and analytics settings. The real Store package is built by the main project's own workflow.

Compresso: https://www.compresso.xyz
