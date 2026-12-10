##@ Homebrew

BREWFILE ?= platforms/darwin/Brewfile

.PHONY: brew-diff
brew-diff: ## Diff Brewfile
	@diff -u --color=auto $(BREWFILE) <(brew bundle dump --file=- --no-describe) || true

.PHONY: brew-check
brew-check: ## Check Brewfile
	@brew bundle check --no-upgrade --file=$(BREWFILE)

# The Brewfile declares packages for macOS only.
ifeq ($(shell uname -s),Darwin)
installcheck: brew-check
diff: brew-diff
endif
