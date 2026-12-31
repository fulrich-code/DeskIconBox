"""Renaming stored files and changing the displayed names of linked items."""
import os

INVALID = set('<>:"/|?*') | {chr(92)}
RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
RESERVED |= {prefix + n for prefix in ("COM", "LPT") for n in "123456789¹²³"}


class RenameError(Exception):
    pass


def norm(path):
    return os.path.normcase(os.path.normpath(str(path)))


def split_name(path):
    name = os.path.basename(os.path.normpath(str(path)))
    if os.path.isdir(path):
        return name, ""
    return os.path.splitext(name)


def is_stored(manager, path):
    st = getattr(manager, "storage", None)
    return bool(st and st.is_stored(path))


def get_alias(box, path):
    names = box.data.get("display_names") or {}
    value = names.get(norm(path)) if isinstance(names, dict) else None
    return value if isinstance(value, str) and value else None


def set_alias(box, path, value):
    names = box.data.get("display_names")
    if not isinstance(names, dict):
        names = {}
        if value:
            box.data["display_names"] = names
    if value:
        names[norm(path)] = value
    else:
        names.pop(norm(path), None)
    if not names:
        box.data.pop("display_names", None)


def original_name(manager, path):
    data = manager.settings.get("renamed_storage_items", {})
    return data.get(norm(path)) if isinstance(data, dict) else None


def editor_text(box, path):
    """Initial inline text and the number of characters to select."""
    label = box.list.label_for(path)
    stem, ext = split_name(path)
    if is_stored(box.manager, path):
        if ext.lower() in (".lnk", ".url"):
            return stem, len(stem)
        return os.path.basename(path), len(stem) if ext else len(os.path.basename(path))
    if ext and ext.lower() not in (".lnk", ".url") and label.lower().endswith(ext.lower()):
        return label, len(label) - len(ext)
    return label, len(label)


def validate(name, filename):
    if not name or not name.strip():
        raise RenameError("Please enter a name.")
    if any(c in INVALID or ord(c) < 32 for c in name):
        raise RenameError('A name cannot contain any of these characters:' + chr(10) + '< > : " / ' + chr(92) + ' | ? *')
    if name.endswith(".") or name.endswith(" ") or name in (".", ".."):
        raise RenameError("A name cannot end with a space or a period.")
    base = filename.split(".", 1)[0].rstrip(" ").upper()
    if base in RESERVED:
        raise RenameError(f'"{name}" is reserved by Windows. Please choose another name.')
    if filename.lower() == "desktop.ini":
        raise RenameError('"desktop.ini" is reserved by Windows. Please choose another name.')
    if len(filename.encode("utf-16-le")) // 2 > 255:
        raise RenameError("This name is too long. Please choose a shorter name.")


def rename_item(box, path, text):
    """Apply a rename. Raises RenameError with a message suitable for the user."""
    from . import storage, winutil

    manager = box.manager
    item = box.list._item_for(path)
    if item is None:
        raise RenameError("This item is no longer in the box.")
    path = item.data(256)
    text = str(text)

    if not is_stored(manager, path):
        from .box import display_name
        value = text.strip()
        if any(ord(c) < 32 for c in value):
            raise RenameError("A name cannot contain control characters.")
        if not value or value == display_name(path):
            set_alias(box, path, None)
        else:
            set_alias(box, path, value)
        box.list.refresh_item(item)
        manager.save_now()
        return path

    st = manager.storage
    if not os.path.lexists(path):
        raise RenameError("This file no longer exists. Use Find file… to locate it before renaming.")

    folder = os.path.dirname(path)
    old_filename = os.path.basename(path)
    stem, ext = split_name(path)
    name = text
    if ext and ext.lower() not in (".lnk", ".url") and name.lower().endswith(ext.lower()):
        name = name[:-len(ext)]
    name = name.lstrip()
    filename = name + ext

    if filename == old_filename:
        return path
    validate(name, filename)
    new = os.path.join(folder, filename)
    case_only = filename.casefold() == old_filename.casefold()

    conflict = RenameError(f'There is already an item named "{filename}" in this box.' + chr(10) +
                           "Please choose another name. Nothing was overwritten.")
    try:
        entries = os.listdir(folder)
    except OSError as exc:
        raise RenameError(f"Could not rename this item:{chr(10)}{exc}")
    for entry in entries:
        if entry.casefold() == filename.casefold():
            if case_only and entry == old_filename:
                continue
            raise conflict
    if not case_only and os.path.lexists(new):
        raise conflict
    for b in manager.boxes:
        for p in b.list.paths():
            if norm(p) == norm(new) and norm(p) != norm(path):
                raise conflict

    try:
        if case_only:
            os.rename(path, new)
            winutil.notify_move(path, new, public_desktop=st.public_desktop)
        else:
            storage.move(path, new, public_desktop=st.public_desktop)
    except FileExistsError:
        raise conflict
    except OSError as exc:
        raise RenameError(f"Could not rename this item:{chr(10)}{exc.strerror or exc}")

    st.record(path, new, "renamed")

    # Existing desktop files with the new name are unrelated; do not pull them into the box.
    if not case_only:
        released = list(manager.settings.get("released_desktop_paths", []))
        for desktop in st.desktops:
            candidate = os.path.join(desktop, filename)
            if os.path.lexists(candidate) and norm(candidate) not in released:
                released.append(norm(candidate))
        if released:
            manager.settings["released_desktop_paths"] = released

    renamed = manager.settings.setdefault("renamed_storage_items", {})
    original = renamed.pop(norm(path), old_filename)
    relocate(manager, path, new)
    if original.casefold() == filename.casefold():
        renamed.pop(norm(new), None)
    else:
        renamed[norm(new)] = original

    for b in manager.boxes:
        for i in range(b.list.count()):
            it = b.list.item(i)
            current = it.data(256)
            if norm(current) == norm(path):
                set_alias(b, path, None)
                it.setData(256, new)
                b.list.refresh_item(it)

    manager._storage_failures.discard(norm(path))
    manager.repairer.invalidate()
    manager.save_now()
    winutil.notify_refresh([folder])
    return new


def relocate(manager, old, new, box=None, keep_old=False):
    """Carry custom names and tracking information over when an item's path changes."""
    if not old or not new:
        return
    old_key, new_key = norm(old), norm(new)
    boxes = [box] if box is not None else manager.boxes
    for b in boxes:
        names = b.data.get("display_names")
        if isinstance(names, dict) and old_key in names:
            if keep_old:
                names[new_key] = names[old_key]
            else:
                value = names.pop(old_key)
                names[new_key] = value

    renamed = manager.settings.get("renamed_storage_items")
    if isinstance(renamed, dict) and old_key in renamed:
        value = renamed[old_key] if keep_old else renamed.pop(old_key)
        st = getattr(manager, "storage", None)
        if st and st.is_stored(new):
            renamed[new_key] = value

    if box is None:
        released = manager.settings.get("released_desktop_paths")
        if isinstance(released, list) and old_key in released:
            manager.settings["released_desktop_paths"] = [
                new_key if p == old_key else p for p in released]
        if old_key in manager._pending_desktop:
            manager._pending_desktop.discard(old_key)
            manager._pending_desktop.add(new_key)


def prune(box):
    """Drop custom display names for items that are no longer in this box."""
    names = box.data.get("display_names")
    if isinstance(names, dict):
        present = {norm(p) for p in box.data.get("items", [])}
        kept = {k: v for k, v in names.items() if k in present and isinstance(v, str) and v}
        if kept:
            box.data["display_names"] = kept
        else:
            box.data.pop("display_names", None)
    elif names is not None:
        box.data.pop("display_names", None)
