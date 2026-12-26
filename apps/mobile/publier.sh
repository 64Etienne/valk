#!/usr/bin/env bash
# Publie l'app pour Expo Go (branche « preview »). Le jeton se donne à chaque fois et n'est jamais écrit :
#   EXPO_TOKEN=… npm run publier -w @valk/mobile -- "message"
# Export séparé et sans bytecode : le compilateur Hermes n'existe pas pour les serveurs ARM.
set -euo pipefail
cd "$(dirname "$0")"
: "${EXPO_TOKEN:?jeton Expo requis (expo.dev, Account settings, Access tokens)}"
npx expo-doctor
npx tsc --noEmit
rm -rf dist
npx expo export --platform ios --no-bytecode --output-dir dist
npx --yes eas-cli@28 update --branch preview --environment production --skip-bundler --input-dir dist \
  --platform ios --message "${1:-mise à jour}" --non-interactive
