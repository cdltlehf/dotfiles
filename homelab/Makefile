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

ifeq ($(strip $(SELFHOST_MODELS_DIR)),)
  SELFHOST_MODELS_DIR := $(XDG_DATA_HOME)/models
endif

responses_files  := $(wildcard $(SELFHOST_MODELS_DIR)/responses/*)
embeddings_files := $(wildcard $(SELFHOST_MODELS_DIR)/embeddings/*)
speech_files     := $(wildcard $(SELFHOST_MODELS_DIR)/speech/*)
transcriptions_file    := $(notdir $(firstword $(wildcard $(SELFHOST_MODELS_DIR)/transcriptions/*.bin)))
image_generations_file := $(notdir $(firstword $(wildcard $(SELFHOST_MODELS_DIR)/image-generations/*.gguf)))
image_edits_dir        := $(notdir $(patsubst %/,%,$(firstword $(wildcard $(SELFHOST_MODELS_DIR)/image-edits/*/))))

detected_profiles :=
compose_env := SELFHOST_MODELS_DIR="$(SELFHOST_MODELS_DIR)"

ifneq ($(strip $(responses_files)),)
  detected_profiles += responses mcp a2a
  ifeq ($(strip $(SELFHOST_RESPONSES_MODEL)),)
    SELFHOST_RESPONSES_MODEL := $(patsubst %.gguf,%,$(notdir $(firstword $(responses_files))))
  endif
  compose_env += SELFHOST_RESPONSES_MODEL="$(SELFHOST_RESPONSES_MODEL)"
endif

ifneq ($(strip $(embeddings_files)),)
  detected_profiles += embeddings
endif

ifneq ($(strip $(speech_files)),)
  detected_profiles += speech
  ifeq ($(strip $(SELFHOST_SPEECH_MODEL)),)
    SELFHOST_SPEECH_MODEL := $(patsubst %.gguf,%,$(notdir $(firstword $(speech_files))))
  endif
  compose_env += SELFHOST_SPEECH_MODEL="$(SELFHOST_SPEECH_MODEL)"
endif

ifneq ($(transcriptions_file),)
  detected_profiles += transcriptions
  ifeq ($(strip $(SELFHOST_TRANSCRIPTIONS_MODEL)),)
    SELFHOST_TRANSCRIPTIONS_MODEL := $(transcriptions_file)
  endif
  compose_env += SELFHOST_TRANSCRIPTIONS_MODEL="$(SELFHOST_TRANSCRIPTIONS_MODEL)"
endif

ifneq ($(image_generations_file),)
  detected_profiles += image-generations
  ifeq ($(strip $(SELFHOST_IMAGE_GENERATIONS_MODEL)),)
    SELFHOST_IMAGE_GENERATIONS_MODEL := $(image_generations_file)
  endif
  compose_env += SELFHOST_IMAGE_GENERATIONS_MODEL="$(SELFHOST_IMAGE_GENERATIONS_MODEL)"
endif

ifneq ($(image_edits_dir),)
  detected_profiles += image-edits
  ifeq ($(strip $(SELFHOST_IMAGE_EDITS_MODEL)),)
    SELFHOST_IMAGE_EDITS_MODEL := $(image_edits_dir)
  endif
  image_edits_root := $(SELFHOST_MODELS_DIR)/image-edits/$(SELFHOST_IMAGE_EDITS_MODEL)
  ifeq ($(strip $(SELFHOST_IMAGE_EDITS_DIFFUSION_MODEL)),)
    SELFHOST_IMAGE_EDITS_DIFFUSION_MODEL := $(patsubst $(image_edits_root)/%,%,$(firstword $(wildcard $(image_edits_root)/diffusion/*.gguf)))
  endif
  ifeq ($(strip $(SELFHOST_IMAGE_EDITS_LLM_MODEL)),)
    SELFHOST_IMAGE_EDITS_LLM_MODEL := $(patsubst $(image_edits_root)/%,%,$(firstword $(filter-out $(image_edits_root)/llm/mmproj%,$(wildcard $(image_edits_root)/llm/*.gguf))))
  endif
  ifeq ($(strip $(SELFHOST_IMAGE_EDITS_LLM_VISION_MODEL)),)
    SELFHOST_IMAGE_EDITS_LLM_VISION_MODEL := $(patsubst $(image_edits_root)/%,%,$(firstword $(wildcard $(image_edits_root)/llm/mmproj*.gguf)))
  endif
  ifeq ($(strip $(SELFHOST_IMAGE_EDITS_VAE_MODEL)),)
    SELFHOST_IMAGE_EDITS_VAE_MODEL := $(patsubst $(image_edits_root)/%,%,$(firstword $(wildcard $(image_edits_root)/vae/*.safetensors $(image_edits_root)/*.safetensors)))
  endif
  compose_env += SELFHOST_IMAGE_EDITS_MODEL="$(SELFHOST_IMAGE_EDITS_MODEL)"
  compose_env += SELFHOST_IMAGE_EDITS_DIFFUSION_MODEL="$(SELFHOST_IMAGE_EDITS_DIFFUSION_MODEL)"
  compose_env += SELFHOST_IMAGE_EDITS_LLM_MODEL="$(SELFHOST_IMAGE_EDITS_LLM_MODEL)"
  compose_env += SELFHOST_IMAGE_EDITS_LLM_VISION_MODEL="$(SELFHOST_IMAGE_EDITS_LLM_VISION_MODEL)"
  compose_env += SELFHOST_IMAGE_EDITS_VAE_MODEL="$(SELFHOST_IMAGE_EDITS_VAE_MODEL)"
endif

# Compose reads COMPOSE_PROFILES itself; set it in the shell or on the command
# line to replace the profiles detected from the model files.
comma := ,
empty :=
space := $(empty) $(empty)
ifeq ($(strip $(COMPOSE_PROFILES)),)
  COMPOSE_PROFILES := $(subst $(space),$(comma),$(strip $(detected_profiles)))
endif
export COMPOSE_PROFILES

active_profiles := $(subst $(comma),$(space),$(COMPOSE_PROFILES))
required_dirs :=
ifneq ($(filter mcp,$(active_profiles)),)
  required_dirs += $(XDG_DATA_HOME)/mcp-server/images $(XDG_DATA_HOME)/mcp-server/audio
endif
ifneq ($(filter image-generations sd,$(active_profiles)),)
  required_dirs += $(SELFHOST_MODELS_DIR)/upscalers $(SELFHOST_MODELS_DIR)/loras
endif
ifneq ($(filter image-edits,$(active_profiles)),)
  required_dirs += $(SELFHOST_MODELS_DIR)/loras
endif

.PHONY: up
up: ## Start services (COMPOSE_PROFILES=...)
	@for d in $(sort $(required_dirs)); do mkdir -p "$$d"; done
	@$(compose_env) $(COMPOSE) up -d

.PHONY: down
down: ## Stop services
	@$(compose_env) $(COMPOSE) down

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
