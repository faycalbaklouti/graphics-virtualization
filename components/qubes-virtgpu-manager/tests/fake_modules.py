"""TEST DOUBLES of qubesadmin and of PyGObject's Gtk, GLib and Pango, and a
loader for the scripts in bin/, so that the CLI and the GTK window run
without qubesd or a display. The Gtk double keeps the GTK 3 behaviour that
the tests assert: show_all() skips a widget with no_show_all set, and a
destroyed widget leaves its size groups and its parent."""

from __future__ import annotations

import html
import importlib.machinery
import importlib.util
import os
import types
from unittest import mock

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")


class QubesException(Exception):
    pass


class QubesDaemonCommunicationError(QubesException):
    pass


def qubesadmin_modules():
    exc = types.ModuleType("qubesadmin.exc")
    exc.QubesException = QubesException
    exc.QubesDaemonCommunicationError = QubesDaemonCommunicationError
    qubesadmin = types.ModuleType("qubesadmin")
    qubesadmin.exc = exc
    qubesadmin.Qubes = mock.Mock(name="qubesadmin.Qubes")
    return {"qubesadmin": qubesadmin, "qubesadmin.exc": exc}


class Widget:
    def __init__(self, *args, **kwargs):
        self.children = []
        self.parent = None
        self.visible = False
        self.no_show_all = False
        self.destroyed = 0
        self.size_groups = []
        self.text = ""
        self.markup = ""
        self.message_type = None
        self.style = StyleContext()

    def __getattr__(self, name):
        if name.startswith("set_"):
            return lambda *args, **kwargs: None
        raise AttributeError(name)

    def add(self, widget):
        self.children.append(widget)
        widget.parent = self

    def pack_start(self, widget, *args):
        self.add(widget)

    pack_end = pack_start

    def remove(self, widget):
        self.children.remove(widget)
        widget.parent = None

    def get_children(self):
        return list(self.children)

    def destroy(self):
        self.destroyed += 1
        for group in list(self.size_groups):
            group.widgets.remove(self)
        self.size_groups.clear()
        for child in list(self.children):
            child.destroy()
        if self.parent is not None:
            self.parent.remove(self)

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def set_visible(self, visible):
        self.visible = bool(visible)

    def get_visible(self):
        return self.visible

    def set_no_show_all(self, value):
        self.no_show_all = value

    def show_all(self):
        if self.no_show_all:
            return
        self.visible = True
        for child in self.children:
            child.show_all()

    def set_text(self, text):
        self.text = text

    def set_markup(self, markup):
        self.markup = markup

    def set_message_type(self, message_type):
        self.message_type = message_type

    def connect(self, *args):
        return 0

    def get_style_context(self):
        return self.style


class StyleContext:
    """A widget's style classes, and in SCREEN_PROVIDERS the providers that
    the window adds for the screen, with their priority"""

    screen_providers = []

    def __init__(self):
        self.classes = set()

    def add_class(self, name):
        self.classes.add(name)

    def has_class(self, name):
        return name in self.classes

    @classmethod
    def add_provider_for_screen(cls, screen, provider, priority):
        cls.screen_providers.append((screen, provider, priority))


class CssProvider:
    def __init__(self):
        self.data = None

    def load_from_data(self, data):
        self.data = data


class InfoBar(Widget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.content = Widget()
        self.content.visible = True
        self.add(self.content)

    def get_content_area(self):
        return self.content


class SizeGroup:
    def __init__(self, *args, **kwargs):
        self.widgets = []

    def add_widget(self, widget):
        self.widgets.append(widget)
        widget.size_groups.append(self)

    def get_widgets(self):
        return list(self.widgets)


def gi_modules():
    ns = types.SimpleNamespace
    gtk = types.ModuleType("gi.repository.Gtk")
    for name in (
        "ApplicationWindow", "Application", "Box", "Frame", "Label", "Button", "ScrolledWindow",
        "ListBox", "ListBoxRow", "Switch", "CheckButton", "MessageDialog", "Dialog", "Entry", "ComboBoxText",
    ):
        setattr(gtk, name, type(name, (Widget,), {}))
    gtk.InfoBar = InfoBar
    gtk.SizeGroup = SizeGroup
    gtk.StyleContext = type("StyleContext", (StyleContext,), {"screen_providers": []})
    gtk.CssProvider = CssProvider
    gtk.STYLE_PROVIDER_PRIORITY_THEME = 200
    gtk.STYLE_PROVIDER_PRIORITY_APPLICATION = 600
    gtk.Orientation = ns(VERTICAL=0, HORIZONTAL=1)
    gtk.SizeGroupMode = ns(HORIZONTAL=1)
    gtk.PolicyType = ns(NEVER=0, AUTOMATIC=1)
    gtk.ShadowType = ns(IN=1)
    gtk.SelectionMode = ns(NONE=0)
    gtk.Align = ns(CENTER=0)
    gtk.MessageType = ns(INFO=0, WARNING=1, QUESTION=2, ERROR=3)
    gtk.DialogFlags = ns(MODAL=1)
    gtk.ButtonsType = ns(YES_NO=4, OK=1)
    gtk.ResponseType = ns(YES=-8, OK=-5, CANCEL=-6)
    gtk.STOCK_CANCEL = "gtk-cancel"
    gtk.STOCK_OK = "gtk-ok"
    glib = types.ModuleType("gi.repository.GLib")
    glib.markup_escape_text = lambda text: html.escape(text, quote=False)
    glib.idle_add = lambda func, *args: func(*args)
    pango = types.ModuleType("gi.repository.Pango")
    pango.EllipsizeMode = ns(END=3)
    gdk = types.ModuleType("gi.repository.Gdk")
    gdk.Screen = ns(get_default=lambda: "default-screen")
    repository = types.ModuleType("gi.repository")
    repository.Gtk, repository.Gdk, repository.GLib, repository.Pango = gtk, gdk, glib, pango
    gi = types.ModuleType("gi")
    gi.require_version = lambda name, version: None
    gi.repository = repository
    return {
        "gi": gi,
        "gi.repository": repository,
        "gi.repository.Gtk": gtk,
        "gi.repository.Gdk": gdk,
        "gi.repository.GLib": glib,
        "gi.repository.Pango": pango,
    }


def load_script(name, module_name):
    """Import bin/NAME, a script without .py, as MODULE_NAME"""
    loader = importlib.machinery.SourceFileLoader(module_name, os.path.join(BIN, name))
    spec = importlib.util.spec_from_loader(module_name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module
