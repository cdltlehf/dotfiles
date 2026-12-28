# Reference: https://skills.sh/

##@ Skills

.PHONY: skills-diff
skills-diff: ## Diff agent skills against Skillsfile
	@./scripts/skills_diff

.PHONY: skills-install
skills-install: ## Install agent skills from Skillsfile
	@./scripts/skills_install
