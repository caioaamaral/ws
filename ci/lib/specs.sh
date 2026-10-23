# Sourced by the jobs unit, integration and smoke: specs <folder> runs the package's specs of tests/<folder> with
# pytest, from the test extra uv keeps in the checkout's .venv (made the first time, nothing on the system). The
# caller's PYTHONPATH goes: a ROS or autoproj environment would hand pytest its own plugins.
specs() {
  if ! command -v uv >/dev/null; then
    echo "   uv is not installed: curl -LsSf https://astral.sh/uv/install.sh | sh"
    return 1
  fi
  local out code
  out=$(cd "$WS_TOOL" && env -u PYTHONPATH uv run --quiet --project "$WS_TOOL" --extra test \
    pytest -q -p no:cacheprovider "$@" 2>&1)
  code=$?
  if ((code == 0)); then tail -1 <<<"$out" | sed 's/^/   /'
  else sed 's/^/   /' <<<"$out" | tail -60; fi
  return $code
}
