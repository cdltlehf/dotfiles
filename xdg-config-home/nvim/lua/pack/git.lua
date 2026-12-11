-- Reference: https://github.com/lewis6991/gitsigns.nvim

local map = vim.keymap.set
local gs = require("gitsigns")

---@return nil
local change_next = function()
  if vim.wo.diff then
    vim.cmd.normal({ "]c", bang = true })
  else
    gs.nav_hunk("next")
  end
end

---@return nil
local change_prev = function()
  if vim.wo.diff then
    vim.cmd.normal({ "[c", bang = true })
  else
    gs.nav_hunk("prev")
  end
end

---@param bufnr integer
---@return nil
local on_attach = function(bufnr)
  map("n", "]c", change_next, { buffer = bufnr, desc = "Next Hunk" })
  map("n", "[c", change_prev, { buffer = bufnr, desc = "Prev Hunk" })
  map("n", "ghp", gs.preview_hunk, { buffer = bufnr, desc = "Preview Hunk" })
  map({ "n", "v" }, "ghr", ":Gitsigns reset_hunk<CR>", { buffer = bufnr, desc = "Reset Hunk" })
  map({ "n", "v" }, "ghs", ":Gitsigns stage_hunk<CR>", { buffer = bufnr, desc = "Stage Hunk" })
end

gs.setup({ word_diff = false, on_attach = on_attach })
