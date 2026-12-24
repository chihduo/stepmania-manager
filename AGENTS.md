# StepMania Studio releases

The maintainer wants every completed Studio patch published so it is available through **Check update…**. Follow any instructions to hold a release or keep work on a feature branch.

1. Check the latest stable GitHub release. Include the next version in `release.json` in each patch commit, following the README's versioning rules. Documentation and test changes alone do not require a release.
2. Test and push the completed patch on `main`. Run the existing **Publish manager release** workflow for that commit and wait for it to finish.
3. Check that the latest stable tag points to the reviewed commit. Verify that the previous version's updater can download and stage the release in a temporary folder. Report the version and release link.
