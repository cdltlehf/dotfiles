SHELL := /bin/bash
.DEFAULT_GOAL := help

XDG_DATA_HOME ?= $(HOME)/.local/share

##@ General

.PHONY: help
help: ## Display help
	@awk ' \
		BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n"} \
		/^[a-zA-Z_0-9-]+:.*?##/ { printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2 } \
		/^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) } \
	' $(MAKEFILE_LIST)

.PHONY: upgrade
upgrade: ## Upgrade locked dependencies of every container
	@for d in $(dir $(wildcard */Makefile)); do $(MAKE) -C "$$d" upgrade || exit; done

##@ Compose

COMPOSE ?= $(shell command -v podman >/dev/null 2>&1 && echo "podman compose" || echo "docker compose")

SELFHOST_MODELS_DIR := $(or $(SELFHOST_MODELS_DIR),$(XDG_DATA_HOME)/models)

capabilities := responses embeddings speech transcriptions image-generations image-edits
responses_glob := responses/*
embeddings_glob := embeddings/*
speech_glob := speech/*
transcriptions_glob := transcriptions/*.bin
image-generations_glob := image-generations/*.gguf
image-edits_glob := image-edits/*/

first_model = $(firstword $(wildcard $(SELFHOST_MODELS_DIR)/$($(1)_glob)))
detected_profiles := $(foreach c,$(capabilities),$(if $(call first_model,$(c)),$(c)))

comma := ,
space := $() $()
COMPOSE_PROFILES := $(or $(COMPOSE_PROFILES),$(subst $(space),$(comma),$(strip $(detected_profiles))))
export COMPOSE_PROFILES
profiles := $(patsubst *,$(capabilities),$(subst $(comma),$(space),$(COMPOSE_PROFILES)))

SELFHOST_RESPONSES_MODEL := $(or $(SELFHOST_RESPONSES_MODEL),$(patsubst %.gguf,%,$(notdir $(call first_model,responses))))
SELFHOST_SPEECH_MODEL := $(or $(SELFHOST_SPEECH_MODEL),$(patsubst %.gguf,%,$(notdir $(call first_model,speech))))
SELFHOST_TRANSCRIPTIONS_MODEL := $(or $(SELFHOST_TRANSCRIPTIONS_MODEL),$(notdir $(call first_model,transcriptions)))
SELFHOST_IMAGE_GENERATIONS_MODEL := $(or $(SELFHOST_IMAGE_GENERATIONS_MODEL),$(notdir $(call first_model,image-generations)))
SELFHOST_IMAGE_EDITS_MODEL := $(or $(SELFHOST_IMAGE_EDITS_MODEL),$(notdir $(patsubst %/,%,$(call first_model,image-edits))))

image_edits_root := $(SELFHOST_MODELS_DIR)/image-edits/$(SELFHOST_IMAGE_EDITS_MODEL)
image_edits_file = $(patsubst $(image_edits_root)/%,%,$(firstword $(1)))
SELFHOST_IMAGE_EDITS_DIFFUSION_MODEL := $(or $(SELFHOST_IMAGE_EDITS_DIFFUSION_MODEL),$(call image_edits_file,$(wildcard $(image_edits_root)/diffusion/*.gguf)))
SELFHOST_IMAGE_EDITS_LLM_MODEL := $(or $(SELFHOST_IMAGE_EDITS_LLM_MODEL),$(call image_edits_file,$(filter-out $(image_edits_root)/llm/mmproj%,$(wildcard $(image_edits_root)/llm/*.gguf))))
SELFHOST_IMAGE_EDITS_LLM_VISION_MODEL := $(or $(SELFHOST_IMAGE_EDITS_LLM_VISION_MODEL),$(call image_edits_file,$(wildcard $(image_edits_root)/llm/mmproj*.gguf)))
SELFHOST_IMAGE_EDITS_VAE_MODEL := $(or $(SELFHOST_IMAGE_EDITS_VAE_MODEL),$(call image_edits_file,$(wildcard $(image_edits_root)/vae/*.safetensors $(image_edits_root)/*.safetensors)))

responses_vars := SELFHOST_RESPONSES_MODEL
speech_vars := SELFHOST_SPEECH_MODEL
transcriptions_vars := SELFHOST_TRANSCRIPTIONS_MODEL
image-generations_vars := SELFHOST_IMAGE_GENERATIONS_MODEL
image-generations_dirs := $(SELFHOST_MODELS_DIR)/upscalers $(SELFHOST_MODELS_DIR)/loras
image-edits_vars := SELFHOST_IMAGE_EDITS_MODEL SELFHOST_IMAGE_EDITS_DIFFUSION_MODEL SELFHOST_IMAGE_EDITS_LLM_MODEL SELFHOST_IMAGE_EDITS_LLM_VISION_MODEL SELFHOST_IMAGE_EDITS_VAE_MODEL
image-edits_dirs := $(SELFHOST_MODELS_DIR)/loras

compose_env := SELFHOST_MODELS_DIR="$(SELFHOST_MODELS_DIR)" $(foreach v,$(foreach p,$(profiles),$($(p)_vars)),$(v)="$($(v))")
required_dirs := $(XDG_DATA_HOME)/mcp-server/images $(XDG_DATA_HOME)/mcp-server/audio $(XDG_DATA_HOME)/mcp-server/videos $(foreach p,$(profiles),$($(p)_dirs))

.PHONY: up
up: ## Start services (COMPOSE_PROFILES=...)
	@for d in $(sort $(required_dirs)); do mkdir -p "$$d"; done
	@$(compose_env) $(COMPOSE) up -d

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

MODAL ?= responses

.PHONY: models-download
models-download: ## Download model from Hugging Face (REPO=... [MODAL=<capability>] [FILE=...])
	@./scripts/models-download "$(REPO)" "$(MODAL)" "$(FILE)" "$(PATTERN)"

.PHONY: models-sync
models-sync: ## Download models listed in SELFHOST_MODELS_FILE (default: ~/.config/homelab/models.toml)
	@./scripts/models-sync "$(SELFHOST_MODELS_FILE)"
