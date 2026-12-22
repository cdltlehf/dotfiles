SHELL := /bin/bash
.DEFAULT_GOAL := help

##@ General

.PHONY: help
help: ## Display help
	@awk ' \
		BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n"} \
		/^[a-zA-Z_0-9-]+:.*?##/ { printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2 } \
		/^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) } \
	' $(MAKEFILE_LIST)

.PHONY: update
update: up ## Build and restart services from the pinned images and locks

.PHONY: upgrade
upgrade: ## Upgrade locks and image snapshots, then update
	@for d in $(dir $(wildcard */Makefile)); do $(MAKE) -C "$$d" upgrade || exit; done
	@$(CURDIR)/../scripts/snapshots $(CURDIR)
	@$(MAKE) update

##@ Compose

COMPOSE ?= $(shell command -v podman >/dev/null 2>&1 && echo "podman compose" || echo "docker compose")

.PHONY: up
up: ## Start services (COMPOSE_PROFILES=...)
	@set -eo pipefail; \
	missing="$$($(COMPOSE) config --format json | jq -r ' \
		.services | to_entries[] | \
		select(.key == "whisper-server" or .key == "sd-server") | \
		select((.value.environment.MODEL // "" | gsub("^\\s+|\\s+$$"; "")) == "") | .key \
	')"; \
	if [[ -n "$${missing}" ]]; then \
		printf 'MODEL is required for active service(s):\n%s\n' "$${missing}" >&2; \
		exit 1; \
	fi
	@$(COMPOSE) up -d --build

.PHONY: down
down: ## Stop services
	@$(COMPOSE) --profile "*" down

.PHONY: build
build: ## Build services (SERVICE=...)
	@$(COMPOSE) --profile "*" build $(SERVICE)

.PHONY: rebuild
rebuild: ## Rebuild services ignoring layer cache (SERVICE=...)
	@$(COMPOSE) --profile "*" build --pull --no-cache $(SERVICE)

.PHONY: ps
ps: ## Status of services
	@$(COMPOSE) ps

.PHONY: logs
logs: ## Follow service logs
	@$(COMPOSE) logs -f

MODAL ?= chat

.PHONY: models-download
models-download: ## Download model from Hugging Face (REPO=... [MODAL=<capability>] [FILE=...])
	@./scripts/models-download "$(REPO)" "$(MODAL)" "$(FILE)" "$(PATTERN)"

.PHONY: models-sync
models-sync: ## Download models listed in SELFHOST_MODELS_FILE (default: ~/.config/homelab/models.toml)
	@./scripts/models-sync "$(SELFHOST_MODELS_FILE)"
