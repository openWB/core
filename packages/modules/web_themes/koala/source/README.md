# openWB Koala web theme (openwb-koala-web-theme)

Koala web theme for openWB

## Install the dependencies

```bash
yarn
# or
npm install
```

### Start the app in development mode (hot-code reloading, error reporting, etc.)

```bash
quasar dev
```

### Lint the files

```bash
yarn lint
# or
npm run lint
```

### Format the files

```bash
yarn format
# or
npm run format
```

### Build the app for production

```bash
quasar build
```

### Customize the configuration

See [Configuring quasar.config.js](https://v2.quasar.dev/quasar-cli-vite/quasar-config-js).

## Settings dialogs and MQTT stores

`useSettingsDialog()` provides its selected MQTT store through
`settingsMqttStoreKey`. Descendants calling `useMqttStore()` without an explicit
Pinia receive that provided store: an isolated draft in dashboard dialogs, or
the live store in normal dialogs. Dashboard mode is fixed for the duration of
an open dialog; draft resources are created on its first dashboard opening.

Without a settings provider, `useMqttStore()` falls back to the app's/active
Pinia live store. This also applies outside a Vue injection context. Code inside
a dialog subtree that explicitly needs live data must pass the **app's Pinia**,
e.g. capture `const livePinia = getActivePinia()` during component setup and use
`useMqttStore(livePinia)`. Passing an explicit Pinia bypasses settings injection.

The exported store definition proxies calls to implement this resolution while
preserving Pinia's definition properties, including `$id` and HMR metadata.
