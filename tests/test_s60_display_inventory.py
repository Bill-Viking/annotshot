"""s60: a warm display pass inventories the folder once, on the Windows model."""
import pytest

from annotshot import recent
from annotshot.scene import Document
from test_s3b2 import picture
from test_s54_stage3_count import seed, w
from test_s57_windows_recent import win


@pytest.mark.parametrize('count', [12, 24], ids=['T1-12-pairs', 'T2-24-pairs'])
def test_display_pass_uses_one_inventory(w, win, count):
    store, pane = w.recent_store, w.recent
    for path in seed(store, count):
        Document(picture(20, 10)).save(str(path.with_suffix('.annotshot')))
    pane.refresh()
    assert pane.list.count() == len(pane._thumbs) == count
    files = store.files()
    win.opens.clear()

    pane._display_files(files)

    roots = sum(parent is None for parent, name, directory, listing in win.opens)
    listings = sum(listing for parent, name, directory, listing in win.opens)
    assert roots <= 1 and listings <= 1, f'root opens={roots}, listing opens={listings}'
    assert pane.list.count() == len(pane._thumbs) == count


def test_cold_display_shares_inventory_with_thumbnail(w, win):
    store, pane = w.recent_store, w.recent
    paths = seed(store, 2)
    for path in paths:
        Document(picture(20, 10, '#FF0000')).save(str(path.with_suffix('.annotshot')))
    pane.refresh()
    expected = [pane.list.item(i).icon().pixmap(recent.THUMB).toImage()
                for i in range(pane.list.count())]
    files = store.files()
    pane._thumbs.clear()
    win.opens.clear()

    pane._display_files(files)

    assert sum(parent is None for parent, _, _, _ in win.opens) == 1
    assert sum(listing for _, _, _, listing in win.opens) == 1
    assert pane.list.count() == 2
    assert [pane.list.item(i).icon().pixmap(recent.THUMB).toImage()
            for i in range(pane.list.count())] == expected


@pytest.mark.parametrize('searching', [False, True])
def test_failed_inventory_gives_no_tile_a_key(w, win, monkeypatch, searching):
    store, pane = w.recent_store, w.recent
    files = seed(store, 2)
    pane.refresh()
    assert len(pane._thumbs) == 2
    calls = []
    def denied():
        calls.append('inventory')
        raise OSError('folder unreadable')
    monkeypatch.setattr(store, '_inventory', denied)

    pane._display_files(files, searching=searching)

    assert calls == ['inventory']
    assert pane.list.count() == (2 if searching else 0)
    assert all(pane.list.item(i).icon().isNull() for i in range(pane.list.count()))
    assert len(pane._thumbs) == (2 if searching else 0)
