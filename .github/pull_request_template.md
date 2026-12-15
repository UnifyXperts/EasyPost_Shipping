## What Changes

<!-- What changes for the user. Name the setting if the change is an option. -->

## How You Tested It

<!-- The tests that you added or ran, and the steps on a site. -->

## Checklist

- [ ] The title starts with a conventional commit type, such as `feat:` or `fix:`.
- [ ] A new feature is an option in EasyPost Settings, off by default.
- [ ] The tests pass: `bench --site <site> run-tests --app easypost_shipping`.
- [ ] `pre-commit run --all-files` passes.
- [ ] The user guide in the wiki is updated, if users see the change.
- [ ] A breaking change has a `BREAKING CHANGE:` footer that explains it.
