"""Golden-тести одиниць (піпс/пункт), ТЗ §3.0 / S0 DoD."""
import pytest

from core.units import SymbolSpec

EURUSD = SymbolSpec("EURUSD", 0.00001, 0.0001, 5, 0.005)
GBPJPY = SymbolSpec("GBPJPY", 0.001, 0.01, 3, 0.5)
XAUUSD = SymbolSpec("XAUUSD", 0.01, 0.10, 2, 5.0)
INDEX = SymbolSpec("IDX", 1.0, 1.0, 0, 10.0)      # «акція/індекс» з прикладу книги: піпс = 1 пункт ціни


@pytest.mark.parametrize("s", [EURUSD, GBPJPY, XAUUSD])
def test_pip_is_10_points(s):
    assert s.pip_in_points == 10


def test_legacy_eps_1_5_points_is_0_15_pip():          # H1: v1 мав ε = 1.5 пункта
    assert EURUSD.points_to_pips(1.5) == pytest.approx(0.15)
    assert EURUSD.points_to_price(1.5) == pytest.approx(0.000015)


def test_price_pips_roundtrip():
    assert EURUSD.pips_to_price(18) == pytest.approx(0.0018)
    assert EURUSD.price_to_pips(0.0018) == pytest.approx(18)
    assert XAUUSD.pips_to_price(25) == pytest.approx(2.5)
    assert GBPJPY.pips_to_price(25) == pytest.approx(0.25)


def test_ceil_to_pip_book_example():                     # гл.4: 0.2% від 7380 = 14.76 → 15
    assert INDEX.ceil_to_pip(0.002 * 7380) == 15


def test_ceil_to_pip_float_noise():                      # 0.0018/0.0001 = 18.000000000000004 → лишається 18
    assert EURUSD.ceil_to_pip(0.0018) == pytest.approx(0.0018)
    assert EURUSD.ceil_to_pip(0.00181) == pytest.approx(0.0019)


def test_decimals_ok():
    assert EURUSD.decimals_ok("1.14979") and not EURUSD.decimals_ok("1.149791")
    assert GBPJPY.decimals_ok("190.123") and not GBPJPY.decimals_ok("190.1234")
