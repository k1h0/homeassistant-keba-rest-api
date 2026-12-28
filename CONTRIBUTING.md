# Contribution guidelines

Contributing to this project should be as easy and transparent as possible, whether it's:

- Reporting a bug
- Discussing the current state of the code
- Submitting a fix
- Proposing new features

## Github is used for everything

Github is used to host code, to track issues and feature requests, as well as accept pull requests.

Pull requests are the best way to propose changes to the codebase.

1. Fork the repo and create your branch from `main`.
2. If you've changed something, update the documentation.
3. Make sure your code lints (using `scripts/lint`).
4. Test you contribution.
5. Issue that pull request!

## Branches and releases

`main` is the only long-lived branch. Merging into it does **not** require a new version: users receive published GitHub releases, not the state of `main`.

### Everyday changes

1. Create a short-lived branch from `main`, for example `feat/...`, `fix/...`, `docs/...` or `chore/...`.
2. If users will notice the change, add a line under `## Unreleased` in `CHANGELOG.md`. Skip this for development-only changes such as test tooling updates.
3. Leave `version` in `manifest.json` unchanged.
4. Open a pull request against `main` and merge it once all checks pass. `main` must always be in a working state.

### Publishing a release

Release whenever enough has accumulated, not after every merge.

1. Pick the version: patch (`1.0.1`) for fixes, minor (`1.1.0`) for new features, major (`2.0.0`) for breaking changes.
2. Open a release pull request that renames `## Unreleased` in `CHANGELOG.md` to `## <version> – <date>`, adds a new empty `## Unreleased` section above it, and sets the same `version` in `custom_components/integration_keba_rest_api/manifest.json`.
3. After merging, create a GitHub release on `main` with the tag `v<version>` and use the changelog section as its description.

For a test version, use a version such as `1.1.0-beta.1` and mark the GitHub release as a pre-release.

### Urgent fixes

If `main` already contains changes that are not ready for release:

1. Create a branch from the latest release tag, for example `git switch -c fix/1.0.1 v1.0.0`.
2. Commit the fix, the changelog section, and the new `version`. Run the tests and linters locally, because the workflows only run for `main` and pull requests against it.
3. Create the GitHub release from that branch, before deleting it.
4. Bring the fix, the changelog section, and the new `version` into `main` with a pull request.

## Any contributions you make will be under the MIT Software License

In short, when you submit code changes, your submissions are understood to be under the same [MIT License](http://choosealicense.com/licenses/mit/) that covers the project. Feel free to contact the maintainers if that's a concern.

## Report bugs using Github's [issues](../../issues)

GitHub issues are used to track public bugs.
Report a bug by [opening a new issue](../../issues/new/choose); it's that easy!

## Write bug reports with detail, background, and sample code

**Great Bug Reports** tend to have:

- A quick summary and/or background
- Steps to reproduce
  - Be specific!
  - Give sample code if you can.
- What you expected would happen
- What actually happens
- Notes (possibly including why you think this might be happening, or stuff you tried that didn't work)

People *love* thorough bug reports. I'm not even kidding.

## Use a Consistent Coding Style

Use [black](https://github.com/ambv/black) to make sure the code follows the style.

## Test your code modification

This custom component is based on [integration_keba_rest_api template](https://github.com/k1h0/integration_keba_rest_api).

It comes with development environment in a container, easy to launch
if you use Visual Studio Code. With this container you will have a stand alone
Home Assistant instance running and already configured with the included
[`configuration.yaml`](./config/configuration.yaml)
file.

## License

By contributing, you agree that your contributions will be licensed under its MIT License.
