import GObject from 'gi://GObject';
import St from 'gi://St';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const STATUS_INTERVAL_SECONDS = 15;

const PLPowerIndicator = GObject.registerClass(
class PLPowerIndicator extends PanelMenu.Button {
    _init(extensionPath) {
        super._init(0.0, 'PLPower', false);

        this._launcher = GLib.build_filenamev([
            GLib.get_home_dir(), '.local', 'bin', 'plpower',
        ]);
        const flatpakLauncher = GLib.build_filenamev([
            GLib.get_home_dir(), '.local', 'bin', 'plpower-flatpak',
        ]);
        if (GLib.file_test(flatpakLauncher, GLib.FileTest.IS_EXECUTABLE))
            this._launcher = flatpakLauncher;
        this._cancellable = new Gio.Cancellable();
        this._refreshing = false;
        this._destroyed = false;
        this._refreshSource = 0;
        this._profileItems = new Map();

        this.add_child(new St.Icon({
            gicon: new Gio.FileIcon({file: Gio.File.new_for_path(
                GLib.build_filenamev([extensionPath, 'id.plpower.PLPower-symbolic.svg'])
            )}),
            style_class: 'system-status-icon',
        }));

        this._statusItem = new PopupMenu.PopupMenuItem('PLPower: membaca status…');
        this._statusItem.sensitive = false;
        this.menu.addMenuItem(this._statusItem);

        this._detailItem = new PopupMenu.PopupMenuItem('Harap tunggu');
        this._detailItem.sensitive = false;
        this.menu.addMenuItem(this._detailItem);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._addCommandItem('Buka Panel Kontrol', ['gui']);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._addProfileItem('Hemat Daya', 'hemat');
        this._addProfileItem('Seimbang', 'normal');
        this._addProfileItem('Performa', 'performa');

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._limit60Item = this._addCommandItem('Batas Cas 60%', ['cas60']);
        this._limit100Item = this._addCommandItem('Batas Cas 100%', ['cas100']);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._addCommandItem('Tes Notifikasi', ['notify-test']);

        this._refreshSource = GLib.timeout_add_seconds(
            GLib.PRIORITY_DEFAULT,
            STATUS_INTERVAL_SECONDS,
            () => {
                this._refreshStatus();
                return GLib.SOURCE_CONTINUE;
            }
        );
        this._refreshStatus();
    }

    _addProfileItem(label, command) {
        const item = new PopupMenu.PopupMenuItem(label);
        item.connect('activate', () => this._runAction([command]));
        this.menu.addMenuItem(item);
        this._profileItems.set(command, {item, label});
    }

    _addCommandItem(label, args) {
        const item = new PopupMenu.PopupMenuItem(label);
        item.connect('activate', () => {
            if (args[0] === 'gui') {
                this._launchGui();
            } else {
                this._runAction(args);
            }
        });
        this.menu.addMenuItem(item);
        return item;
    }

    _launcherExists() {
        return GLib.file_test(this._launcher, GLib.FileTest.IS_EXECUTABLE);
    }

    _launchGui() {
        if (!this._launcherExists()) {
            Main.notify('PLPower', 'Launcher ~/.local/bin/plpower tidak ditemukan.');
            return;
        }
        try {
            Gio.Subprocess.new(
                [this._launcher, 'gui'],
                Gio.SubprocessFlags.NONE
            );
        } catch (error) {
            Main.notify('PLPower', `Gagal membuka panel: ${error.message}`);
        }
    }

    _runAction(args) {
        if (!this._launcherExists()) {
            Main.notify('PLPower', 'Launcher ~/.local/bin/plpower tidak ditemukan.');
            return;
        }
        this._runCommand(args, (success, _stdout, stderr) => {
            if (!success && stderr.trim())
                Main.notify('PLPower', stderr.trim());
            this._refreshStatus();
        });
    }

    _runCommand(args, callback) {
        let process;
        try {
            process = Gio.Subprocess.new(
                [this._launcher, ...args],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
            );
        } catch (error) {
            if (!this._destroyed)
                callback(false, '', error.message);
            return;
        }

        process.communicate_utf8_async(null, this._cancellable, (source, result) => {
            if (this._destroyed)
                return;
            try {
                const [, stdout, stderr] = source.communicate_utf8_finish(result);
                callback(source.get_successful(), stdout, stderr);
            } catch (error) {
                if (!this._destroyed && !error.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    callback(false, '', error.message);
            }
        });
    }

    _refreshStatus() {
        if (this._refreshing || !this._launcherExists()) {
            if (!this._launcherExists()) {
                this._statusItem.label.text = 'PLPower belum terpasang';
                this._detailItem.label.text = 'Pasang Flatpak dan integrasi desktop PLPower';
            }
            return;
        }

        this._refreshing = true;
        this._runCommand(['status', '--json'], (success, stdout, stderr) => {
            this._refreshing = false;
            if (!success) {
                this._statusItem.label.text = 'PLPower: status tidak tersedia';
                this._detailItem.label.text = stderr.trim() || 'Periksa plpower doctor';
                return;
            }

            try {
                const data = JSON.parse(stdout);
                const battery = data.battery?.capacity !== null &&
                    data.battery?.capacity !== undefined
                    ? `${data.battery.capacity}%`
                    : 'tidak terdeteksi';
                const mode = data.mode_label ?? 'Tidak diketahui';
                const temperature = data.cpu_temp_c !== null &&
                    data.cpu_temp_c !== undefined
                    ? `${Number(data.cpu_temp_c).toFixed(1)} °C`
                    : 'suhu tidak tersedia';
                const limit = data.conservation?.supported &&
                    data.conservation?.limit !== null
                    ? ` • Batas ${data.conservation.limit}%`
                    : '';

                this._statusItem.label.text = `Baterai ${battery} • ${mode}`;
                this._detailItem.label.text = `${temperature}${limit}`;
                this._limit60Item.sensitive = Boolean(data.conservation?.supported);
                this._limit100Item.sensitive = Boolean(data.conservation?.supported);

                for (const [command, entry] of this._profileItems) {
                    const active = data.mode === command;
                    entry.item.sensitive = Boolean(data.backend);
                    entry.item.label.text = `${active ? '● ' : ''}${entry.label}`;
                }
            } catch (error) {
                this._statusItem.label.text = 'PLPower: respons tidak valid';
                this._detailItem.label.text = error.message;
            }
        });
    }

    destroy() {
        this._destroyed = true;
        if (this._refreshSource) {
            GLib.source_remove(this._refreshSource);
            this._refreshSource = 0;
        }
        this._cancellable.cancel();
        super.destroy();
    }
});

export default class PLPowerExtension extends Extension {
    enable() {
        this._nameOwner = Gio.bus_own_name(
            Gio.BusType.SESSION, 'id.plpower.PLPower.GnomeIndicator',
            Gio.BusNameOwnerFlags.NONE, null, null, null
        );
        this._indicator = new PLPowerIndicator(this.path);
        Main.panel.addToStatusArea('plpower', this._indicator, 0, 'right');
    }

    disable() {
        if (this._nameOwner) {
            Gio.bus_unown_name(this._nameOwner);
            this._nameOwner = 0;
        }
        this._indicator?.destroy();
        this._indicator = null;
    }
}
