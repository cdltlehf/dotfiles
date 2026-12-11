local M = {}

-- These suffixes are this repository's own naming, not a shared convention.
-- Each one names a processing step, and the outermost one runs first:
-- <name>.<snippet>.<template> goes through projectionist placeholders and
-- then expands as an LSP snippet.
M.TEMPLATE_SUFFIX = "template"
M.SNIPPET_SUFFIX = "snippet"

---@param name string
---@param suffix string
---@return string name without the suffix
---@return boolean stripped whether the name had the suffix
local function strip_suffix(name, suffix)
  local stripped, count = name:gsub("%." .. vim.pesc(suffix) .. "$", "")
  return stripped, count > 0
end

---@param path string template path
---@return string name the name of the file that the template creates
---@return boolean snippet whether the template expands as a snippet
function M.parse_name(path)
  return strip_suffix((strip_suffix(path, M.TEMPLATE_SUFFIX)), M.SNIPPET_SUFFIX)
end

local template_dir = os.getenv("XDG_TEMPLATES_DIR")
if not template_dir or template_dir == "" then
  template_dir = vim.fs.joinpath(vim.env.HOME, "Templates")
end
template_dir = vim.fs.normalize(template_dir)

---@param file string
---@return string[]?
local function read_template(file)
  if vim.fn.filereadable(file) == 0 then
    return nil
  end
  local lines = vim.fn.readfile(file)
  local _, is_template = strip_suffix(file, M.TEMPLATE_SUFFIX)
  if not is_template then
    lines = vim.tbl_map(function(line)
      return (line:gsub("[{}]", { ["{"] = "{open}", ["}"] = "{close}" }))
    end, lines)
  end
  return lines
end

---@param name string
---@param opts? { root?: string, depth?: integer }
---@return table<string, any>
function M.load_projections(name, opts)
  opts = opts or {}
  local dir = vim.fs.joinpath(opts.root or template_dir, name)
  local depth = opts.depth or -1
  local projections = {}
  for path, kind in vim.fs.dir(dir, { depth = depth < 0 and math.huge or depth }) do
    if kind ~= "directory" then
      local base, snippet = M.parse_name(path)
      local pattern = (base:gsub("{}", "*"):gsub("^dot_", "."):gsub("/dot_", "/."))
      local parent = pattern:match("([^/]+)/[^/]*%*[^/]*$")
      projections[pattern] = {
        type = parent and parent:match("^(.+)s$"),
        template = read_template(vim.fs.joinpath(dir, path)),
        snippet = snippet or nil,
      }
    end
  end
  return projections
end

-- A snippet template expands after projectionist applies it, so its tabstops
-- can be filled in order.
vim.api.nvim_create_autocmd("User", {
  pattern = "ProjectionistApplyTemplate",
  group = vim.api.nvim_create_augroup("projectionist_snippet", { clear = true }),
  callback = function()
    if vim.tbl_isempty(vim.fn["projectionist#query"]("snippet")) then
      return
    end
    local lines = vim.api.nvim_buf_get_lines(0, 0, -1, false)
    vim.api.nvim_buf_set_lines(0, 0, -1, false, {})
    local ok, err = pcall(vim.snippet.expand, table.concat(lines, "\n"))
    if not ok then
      vim.api.nvim_buf_set_lines(0, 0, -1, false, lines)
      vim.notify("Template is not a valid snippet: " .. err, vim.log.levels.ERROR)
    end
  end,
})

---@param opts? { root?: string }
function M.fallback(opts)
  opts = opts or {}
  local dir = opts.root or template_dir
  vim.api.nvim_create_autocmd("BufNewFile", {
    group = vim.api.nvim_create_augroup("projectionist_fallback", { clear = true }),
    callback = function(args)
      if not vim.tbl_isempty(vim.fn["projectionist#query"]("template")) then
        return
      end
      local file = vim.fs.joinpath(dir, vim.fs.basename(args.file))
      if vim.fn.filereadable(file) == 1 then
        vim.api.nvim_buf_set_lines(args.buf, 0, -1, false, vim.fn.readfile(file))
      end
    end,
  })
end

return M
