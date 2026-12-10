from faugus.language_config import *
from faugus.core import update_json_file, ConcurrentUpdateError
import json
import copy


class ConfigManager:
    def __init__(self):
        self.default_config = {
            'auto-close-on-launch': 'False',
            'default-prefix': PREFIXES_DIR,
            'mangohud': 'False',
            'gamemode': 'False',
            'discord-rpc-enabled': 'False',
            'sdl-enabled': 'False',
            'no-sleep-enabled': 'False',
            'default-runner': 'Proton-CachyOS Latest',
            'lossless-location': '',
            'gpu': '',
            'splash-window-enabled': 'True',
            'system-tray': 'False',
            'autostart-enabled': 'False',
            'mono-icon': 'False',
            'interface-mode': 'Covers',
            'labels-enabled': 'True',
            'zoom-enabled': 'False',
            'auto-create-shortcuts': 'False',
            'wayland': 'False',
            'wow64': 'False',
            'language': lang,
            'show-hidden': 'False',
            'automatic-updates': 'True',
            'show-donate': 'True',
            'donate-last': '',
            'playtime': 0,
            'gamepad-navigation': 'False',
            'minimized-startup-enabled': 'False',
            'categories-enabled': 'False',
            'auto-hide-enabled': 'False',
            'sort-enabled': 'True',
            'header-bar': 'False',
            'hide-title-bar': 'False',
            'backup-auto-enabled': 'False',
            'backup-frequency': 'daily',
            'backup-target-day': '0',
            'backup-dest-dir': '',
            'backup-last-date': '',
            'startup-window-size': 'None',
            'interface-theme': 'system',
            'accent-mode': 'launcher',
            'accent-color': 'rgb(145,145,247)',
            'theme-engine': 'adwaita',
            'steamgriddb-api-key': '',
            'steamgriddb-enabled': 'False',
            'background-mode': 'default',
            'overview-color-mode': 'default',
            'widget-color-mode': 'default',
            'background-color': 'rgb(61,174,233)',
            'overview-color': 'rgb(61,174,233)',
            'banner-enabled': 'True',
            'grid-position': 'Top',
            'grid-orientation': 'Vertical',
            'grid-max-children-enabled': 'False',
            'grid-max-children-per-line': '20',
            'home-enabled': 'False',
            'overview-enabled': 'False',
            'width': '1280',
            'height': '720',
            'cover-size': '100',
            'sort': 'alpha',
            'category': 'all',
            'steam-user': 'all',
            'import-folders': [],
            'setup-complete': 'False',
            'launch-queue': '[]',
        }

        self.config = {}
        self.load_config()

    def load_config(self):
        try:
            with open(CONFIG_FILE_DIR, "r", encoding="utf-8") as source:
                self.config = json.load(source)
        except FileNotFoundError:
            self.config = {}
        if not isinstance(self.config, dict):
            raise ValueError(f"Unexpected configuration format in {CONFIG_FILE_DIR}")
        self._snapshot = copy.deepcopy(self.config)

        updated = False
        for key, default_value in self.default_config.items():
            if key not in self.config:
                self.config[key] = default_value
                updated = True

        if updated or not os.path.isfile(CONFIG_FILE_DIR):
            self.save_config()

    def save_config(self):
        changes = {key: value for key, value in self.config.items()
                   if key not in self._snapshot or self._snapshot[key] != value}
        def merge(current):
            for key, value in changes.items():
                if key not in self._snapshot and self.default_config.get(key) == value:
                    current.setdefault(key, value)
                else:
                    if (key in self._snapshot and current.get(key) != self._snapshot[key]
                            and current.get(key) != value):
                        raise ConcurrentUpdateError(f"Setting {key!r} changed in another process; reload and try again")
                    current[key] = value
            return current.copy()
        self.config = update_json_file(CONFIG_FILE_DIR, dict, merge)
        self._snapshot = copy.deepcopy(self.config)

    def get_accent_color(self):
        if self.config.get('accent-mode') == 'custom':
            return self.config.get('accent-color')
        if self.config.get('accent-mode') == 'launcher':
            return 'rgb(145,145,247)'
        return 'system'

    def set_value(self, key, value):
        if key not in self.default_config:
            return

        self.config[key] = str(value)
