vim.g.mapleader = " "
local opt = vim.opt

opt.colorcolumn = "+1"
opt.completeopt:append({ "menuone", "noinsert", "noselect" })
opt.foldlevel = 99
opt.ignorecase = true
opt.laststatus = 3
opt.list = true
opt.number = true
opt.showmode = false
opt.signcolumn = "yes"
opt.smartcase = true
opt.spell = true
opt.undofile = true
opt.wildmode = { "longest:full", "full" }
opt.wrap = false

vim.cmd.packadd("statusline")
