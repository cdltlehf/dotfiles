# Requires GNU make 3.82 or later for .SHELLFLAGS.
ifeq ($(filter oneshell,$(.FEATURES)),)
$(error GNU make 3.82 or later is required)
endif

MAKEFLAGS += --warn-undefined-variables
MAKEFLAGS += --no-builtin-rules
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help
.DELETE_ON_ERROR:
.SUFFIXES:

##@ General

.PHONY: help
help: ## Display help
	@awk ' \
		BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n"} \
		/^[a-zA-Z_0-9-]+:.*?##/ { printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2 } \
		/^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) } \
	' $(MAKEFILE_LIST)

##@ Compose

COMPOSE ?= $(shell command -v podman >/dev/null 2>&1 && echo "podman compose" || echo "docker compose")
SERVICE ?=

.PHONY: up
up: ## Start services (COMPOSE_PROFILES=...)
	@$(COMPOSE) up -d --build

.PHONY: down
down: ## Stop services
	@$(COMPOSE) --profile "*" down

.PHONY: build
build: ## Build services (SERVICE=...)
	@$(COMPOSE) --profile "*" build $(if $(SERVICE),"$(SERVICE)")

.PHONY: rebuild
rebuild: ## Rebuild services ignoring layer cache (SERVICE=...)
	@$(COMPOSE) --profile "*" build --pull --no-cache $(if $(SERVICE),"$(SERVICE)")

.PHONY: ps
ps: ## Status of services
	@$(COMPOSE) ps

.PHONY: logs
logs: ## Follow service logs
	@$(COMPOSE) logs -f

.PHONY: upgrade
upgrade: ## Upgrade locks and image snapshots, then rebuild and restart
	@for d in $(dir $(wildcard */Makefile)); do $(MAKE) -C "$$d" upgrade || exit; done
	@$(MAKE) up
