## Summary

<!-- Briefly describe what this pull request changes and why. -->

## Verification

- [ ] `./tests/run_all.sh` passes locally (self-hosting `stage2 == stage3` fixpoint, baseline ISA checks, memory modes, multithreading suites, fuzzer, and cross-target audit)
- [ ] `./tests/run_tests.sh --tier=pr` passes locally (red-team C11 differential/EMI/chaos fuzzers, optimizer/verifier bypasses, C-ABI interop, math ULP oracle, and toolchain matrix)
- [ ] `./tests/build_win64_suite.sh build/win64_ci` and `./tests/build_macos_suite.sh build/macos_ci` succeed (if compiler, `std/`, runtime, or tests changed)
- [ ] New source files include the FSPL-1.0 license header (and Section 5.2 Runtime Component notice if in `std/` or runtime support)

## Contributor License Agreement (CLA) and Sign-Off

Before this pull request can be merged, review `CLA.md` and `LICENSE.md` (FSPL-1.0) and confirm each item:

- [ ] **CLA Acceptance:** I have read and agree to the FicshScript Contributor License Agreement (`CLA.md`) and `LICENSE.md` (FSPL-1.0), including the License Steward relicensing grant (FSPL-1.0 Section 3.6 / CLA Section 2.2). I understand that I retain copyright in my contribution and that copies distributed under FSPL-1.0 remain publicly available under FSPL-1.0.
- [ ] **Commit Sign-Off:** Every commit in this pull request includes a `Signed-off-by: Name <email>` trailer (`git commit -s`).
- [ ] **Authority and Third-Party Code:** I have the legal authority to submit this contribution (including employer authorization, if applicable), and any third-party material under a separate license is clearly noted below.

<!-- If submitting on behalf of an organization or including separately licensed third-party code, note details here: -->
