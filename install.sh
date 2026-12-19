#!/usr/bin/env bash
# AxiomLang (axlc) Automated Universal Installer for Linux (Ubuntu / Debian / Fedora / Arch)
set -e

echo "================================================================================"
echo "  AxiomLang Compiler & Toolchain (axlc) Installer for Linux"
echo "================================================================================"

INSTALL_DIR="/usr/local/bin"
SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cd "$SOURCE_DIR"
make build-asm build-axpm build-lsp
sudo make install INSTALL_PREFIX="$INSTALL_DIR"

# 4. Register MIME type & syntax file associations for .axl and .axlui
if [ -d "/usr/share/mime/packages" ]; then
    echo " [*] Registering .axl and .axlui file associations..."
    sudo tee /usr/share/mime/packages/axiomlang.xml > /dev/null << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="text/x-axiom">
    <comment>AxiomLang Source File</comment>
    <glob pattern="*.axl"/>
  </mime-type>
  <mime-type type="text/x-axlui">
    <comment>AxiomLang Visual UI Specification</comment>
    <glob pattern="*.axlui"/>
  </mime-type>
</mime-info>
EOF
    sudo update-mime-database /usr/share/mime > /dev/null 2>&1 || true
fi

echo "================================================================================"
echo "  [SUCCESS] AxiomLang (axlc) successfully installed!"
echo "  Try running:"
echo "    axlc -run examples/01_hello_world.axl"
echo "    axlc -o my_app examples/09_axlui_gui_studio.axl"
echo "================================================================================"
