"""FR-013: blok analisis live yang sudah selesai direkam dan belum diantrekan."""

from klipin.worker.handlers.record_live import due_blocks

BLOCK = 300_000


def test_two_finished_blocks_after_twelve_minutes():
    assert due_blocks(12 * 60_000, BLOCK, 0) == [(0, 300_000), (300_000, 600_000)]


def test_already_queued_blocks_are_skipped():
    assert due_blocks(12 * 60_000, BLOCK, 2) == []
    assert due_blocks(12 * 60_000, BLOCK, 1) == [(300_000, 600_000)]


def test_unfinished_block_is_not_due():
    assert due_blocks(299_999, BLOCK, 0) == []
    assert due_blocks(300_000, BLOCK, 0) == [(0, 300_000)]
