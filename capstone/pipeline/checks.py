"""Data checks. Each one raises CheckFailed with a message that says what is wrong."""
from . import settings


class CheckFailed(Exception):
    pass


def require(ok, message):
    if not ok:
        raise CheckFailed(message)


def check_monthly_signs(signs, today):
    """One row per country: its latest monthly values and `as_of`, the month they are from."""
    for sign in signs.columns.drop('as_of'):
        count = signs[sign].notna().sum()
        require(count >= settings.MIN_MONTHLY_COUNTRIES,
                f'Only {count} countries have monthly {sign} (need {settings.MIN_MONTHLY_COUNTRIES})')
    typical = signs['as_of'].sort_values().iloc[len(signs) // 2]   # not the newest: a few early reporters would hide stale data
    age = (today - typical).n
    require(age <= settings.MAX_MONTHLY_AGE,
            f'Monthly data is {age} months old for the typical country ({typical}); the limit is {settings.MAX_MONTHLY_AGE}')


def check_watchlist(watch, previous):
    """The new watchlist against the live one. One row per country."""
    require(not watch['country_code'].duplicated().any() and watch['country_code'].notna().all(),
            'Watchlist has duplicate or blank country codes')
    gone = set(previous['country_code']) - set(watch['country_code'])
    require(not gone, f'Countries missing from the watchlist: {sorted(gone)}')
    for column in [c for c in watch.columns if c.startswith('Risk ') or ' risk ' in c]:
        require(watch[column].dropna().between(0, 100).all(), f'{column} is not between 0 and 100')
    for column in previous.columns:
        before, after = previous[column].notna().sum(), watch[column].notna().sum() if column in watch else 0
        require(after >= before * (1 - settings.MAX_FILLED_DROP), f'{column} lost values: {before} filled before, {after} now')
