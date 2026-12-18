SHELL := /bin/bash
.DEFAULT_GOAL := help

XDG_CONFIG_HOME ?= $(HOME)/.config
XDG_DATA_HOME ?= $(HOME)/.local/share
XDG_STATE_HOME ?= $(HOME)/.local/state
XDG_CACHE_HOME ?= $(HOME)/.cache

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

SELFHOST_MODELS_DIR := $(or $(SELFHOST_MODELS_DIR),$(XDG_DATA_HOME)/models)
SELFHOST_MCP_DATA_DIR := $(or $(SELFHOST_MCP_DATA_DIR),$(XDG_DATA_HOME)/mcp-server)
SELFHOST_MCP_CACHE_DIR := $(or $(SELFHOST_MCP_CACHE_DIR),$(XDG_CACHE_HOME)/mcp-server)
SELFHOST_A2A_AGENTS_DIR := $(or $(SELFHOST_A2A_AGENTS_DIR),$(XDG_CONFIG_HOME)/a2a/agents)
SELFHOST_A2A_STATE_DIR := $(or $(SELFHOST_A2A_STATE_DIR),$(XDG_STATE_HOME)/a2a)

capabilities := chat embeddings tts stt image

first_model = $(firstword $(wildcard $(SELFHOST_MODELS_DIR)/$(1)/bundles/*))
detected_profiles := $(foreach c,$(capabilities),$(if $(call first_model,$(c)),$(c)))

comma := ,
space := $() $()
COMPOSE_PROFILES := $(or $(COMPOSE_PROFILES),$(subst $(space),$(comma),$(strip $(detected_profiles))))
export COMPOSE_PROFILES
profiles := $(patsubst *,$(capabilities),$(subst $(comma),$(space),$(COMPOSE_PROFILES)))

SELFHOST_CHAT_MODEL := $(or $(SELFHOST_CHAT_MODEL),$(notdir $(call first_model,chat)))
SELFHOST_EMBEDDINGS_MODEL := $(or $(SELFHOST_EMBEDDINGS_MODEL),$(notdir $(call first_model,embeddings)))
SELFHOST_TTS_MODEL := $(or $(SELFHOST_TTS_MODEL),$(notdir $(call first_model,tts)))
SELFHOST_STT_MODEL := $(or $(SELFHOST_STT_MODEL),$(notdir $(call first_model,stt)))
SELFHOST_IMAGE_MODEL := $(or $(SELFHOST_IMAGE_MODEL),$(notdir $(call first_model,image)))

chat_vars := SELFHOST_CHAT_MODEL
embeddings_vars := SELFHOST_EMBEDDINGS_MODEL
tts_vars := SELFHOST_TTS_MODEL
stt_vars := SELFHOST_STT_MODEL
image_vars := SELFHOST_IMAGE_MODEL
image_dirs := $(SELFHOST_MODELS_DIR)/image/upscalers $(SELFHOST_MODELS_DIR)/image/loras

compose_env := $(foreach v,SELFHOST_MODELS_DIR SELFHOST_MCP_DATA_DIR SELFHOST_MCP_CACHE_DIR SELFHOST_A2A_AGENTS_DIR SELFHOST_A2A_STATE_DIR,$(v)="$($(v))") $(foreach v,$(foreach p,$(profiles),$($(p)_vars)),$(v)="$($(v))")
required_dirs := $(SELFHOST_MCP_DATA_DIR) $(SELFHOST_MCP_CACHE_DIR) $(SELFHOST_A2A_AGENTS_DIR) $(SELFHOST_A2A_STATE_DIR) $(foreach p,$(profiles),$($(p)_dirs))
unset_model_vars := $(strip $(foreach v,$(foreach p,$(profiles),$($(p)_vars)),$(if $($(v)),,$(v))))

.PHONY: up
up: ## Start services (COMPOSE_PROFILES=...)
	$(if $(unset_model_vars),$(error Enabled profiles need $(unset_model_vars)))
	@for d in $(sort $(required_dirs)); do mkdir -p "$$d"; done
	@$(compose_env) $(COMPOSE) up -d --build

.PHONY: down
down: ## Stop services
	@$(compose_env) $(COMPOSE) --profile "*" down

.PHONY: build
build: ## Build services (SERVICE=...)
	@$(compose_env) $(COMPOSE) --profile "*" build $(SERVICE)

.PHONY: rebuild
rebuild: ## Rebuild services ignoring layer cache (SERVICE=...)
	@$(compose_env) $(COMPOSE) --profile "*" build --pull --no-cache $(SERVICE)

.PHONY: ps
ps: ## Status of services
	@$(compose_env) $(COMPOSE) ps

.PHONY: env
env: ## Show resolved Compose profiles and model variables
	@printf 'COMPOSE_PROFILES=%s\n' "$(COMPOSE_PROFILES)"
	@for var in $(compose_env); do printf '%s\n' "$$var"; done

.PHONY: logs
logs: ## Follow service logs
	@$(compose_env) $(COMPOSE) logs -f

MODAL ?= chat

.PHONY: models-download
models-download: ## Download model from Hugging Face (REPO=... [MODAL=<capability>] [FILE=...])
	@./scripts/models-download "$(REPO)" "$(MODAL)" "$(FILE)" "$(PATTERN)"

.PHONY: models-sync
models-sync: ## Download models listed in SELFHOST_MODELS_FILE (default: ~/.config/homelab/models.toml)
	@./scripts/models-sync "$(SELFHOST_MODELS_FILE)"
