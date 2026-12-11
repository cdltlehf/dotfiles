-- Reference: https://neovim.io/doc/user/filetype.html

local templates = require("pack.projectionist.templates")

vim.filetype.add({
  extension = {
    [templates.TEMPLATE_SUFFIX] = function(path)
      local name = templates.parse_name(path)
      return (vim.filetype.match({ filename = name }) or "template") .. ".projectionist"
    end,
  },
})
