#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python3 solar_protocol_test.py
node test_node_red.js
