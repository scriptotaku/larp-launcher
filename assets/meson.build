install_data(
  'larp-launcher.png',
  'faugus-launcher-raster.png',
  'gamecontrollerdb.txt',
)

install_data(
  'faugus-add-symbolic.svg',
  'faugus-close-symbolic.svg',
  'faugus-kill-symbolic.svg',
  'faugus-import-symbolic.svg',
  'faugus-play-symbolic.svg',
  'faugus-reboot-symbolic.svg',
  'faugus-settings-symbolic.svg',
  'faugus-statistics-symbolic.svg',
  'faugus-storage-symbolic.svg',
  'faugus-session-symbolic.svg',
  'faugus-shutdown-symbolic.svg',
  'faugus-stop-symbolic.svg',
  install_dir: get_option('datadir') / 'icons' / 'hicolor' / 'scalable' / 'actions',
)

install_data(
  'larp-launcher.svg',
  # The SVG uses a relative image href. Keep the raster beside the icon so
  # GTK, desktop launchers, and icon themes can resolve it from any prefix.
  'larp-launcher.png',
  'faugus-launcher.svg',
  'faugus-mono.svg',
  install_dir: get_option('datadir') / 'icons' / 'hicolor' / 'scalable' / 'apps',
)

install_data(
  # Keep the desktop icon as a standalone raster.  The SVG aliases used to
  # embed the PNG through a relative <image href>, which GTK's icon loader can
  # crash on when the hicolor cache resolves the application ID icon.
  'larp-launcher.png',
  install_dir: get_option('datadir') / 'icons' / 'hicolor' / 'scalable' / 'apps',
  rename: 'io.github.faugus.faugus-launcher.png',
)

install_data(
  'hicolor.index.theme',
  install_dir: get_option('datadir') / 'icons' / 'hicolor',
  rename: 'index.theme',
)
