# Add the shared tools only to web login shells.
if [ "${HERMES_AGENT_BROWSER_BIN_DIR:-}" = /usr/local/libexec/potato-web/client ]; then
    case ":$PATH:" in
        *:/usr/local/libexec/potato-web/bin:*) ;;
        *) export PATH="/usr/local/libexec/potato-web/bin:$PATH" ;;
    esac
fi
