"""Data checks. Each one raises CheckFailed with a message that says what is wrong."""
from . import settings


# Its own error type, so a data problem is easy to tell apart from a bug or a network error.
class CheckFailed(Exception):
    pass


# Like assert, but it always runs (Python can switch asserts off) and gives a readable message.
def require(ok, message):
    if not ok:
        raise CheckFailed(message)


MONTHLY_SIGNS = {'reserves_usd': 'reserves_as_of', 'inflation_pct': 'inflation_as_of'}   # sign: the month it is from


def check_monthly_signs(signs, today):
    """One row per country: its latest monthly values and the month each one is from."""
    for sign, month in MONTHLY_SIGNS.items():
        # How many countries have this sign. If the whole column is missing, that counts as zero.
        count = signs[sign].notna().sum() if sign in signs else 0
        require(count >= settings.MIN_MONTHLY_COUNTRIES,
                f'Only {count} countries have monthly {sign} (need {settings.MIN_MONTHLY_COUNTRIES})')
        # Line the countries up from oldest to newest month and take the one in the middle.
        months = signs[month].dropna().sort_values()
        typical = months.iloc[len(months) // 2]   # not the newest: a few early reporters would hide stale data
        # Subtracting two months gives an offset; .n is the number of months in it.
        age = (today - typical).n
        require(age <= settings.MAX_MONTHLY_AGE,
                f'Monthly {sign} is {age} months old for the typical country ({typical}); the limit is {settings.MAX_MONTHLY_AGE}')


def check_watchlist(watch, previous):
    """The new watchlist against the live one. One row per country."""
    # Each country must appear exactly once, or later joins would multiply rows.
    require(not watch['country_code'].duplicated().any() and watch['country_code'].notna().all(),
            'Watchlist has duplicate or blank country codes')
    # Every country in the live file must still be there. New countries are allowed.
    gone = set(previous['country_code']) - set(watch['country_code'])
    require(not gone, f'Countries missing from the watchlist: {sorted(gone)}')
    # The score columns, e.g. 'Risk 2026' and 'Reserves risk 2026'. Blank scores are fine: those countries are not scored.
    for column in [c for c in watch.columns if c.startswith('Risk ') or ' risk ' in c]:
        require(watch[column].dropna().between(0, 100).all(), f'{column} is not between 0 and 100')
    # A column that suddenly loses values usually means a source broke. A column that is gone counts as 0 filled.
    for column in previous.columns:
        before, after = previous[column].notna().sum(), watch[column].notna().sum() if column in watch else 0
        require(after >= before * (1 - settings.MAX_FILLED_DROP), f'{column} lost values: {before} filled before, {after} now')


def blank_impossible(extra):
    """The extra indicators with impossible values made blank, and the list of what was blanked."""
    extra, blanked = extra.copy(), []
    for column, (low, high) in settings.POSSIBLE.items():
        # Blanks are not wrong, so only look at values that are there.
        bad = extra[column].notna() & ~extra[column].between(low, high)
        blanked += [f'{row.country_code} {row.year} {column}: {value:,.1f}'
                    for row, value in zip(extra[bad].itertuples(), extra.loc[bad, column])]
        extra[column] = extra[column].mask(bad)
    # A few are a slip at the source. Many mean the whole download is suspect.
    require(len(blanked) <= settings.MAX_IMPOSSIBLE,
            f'{len(blanked)} impossible values (limit {settings.MAX_IMPOSSIBLE}): {blanked}')
    return extra, blanked


def check_revision(new, old, keys):
    """A new download against the one that is live. keys: the country and year columns, in that order."""
    require(new[keys].notna().all(axis=None) and not new.duplicated(keys).any(),
            f'The download has blank or repeated {" and ".join(keys)}')
    for key in keys:   # one lost year is under 5% of the values, so the rule on lost values would miss it
        gone = sorted(set(old[key]) - set(new[key]))
        require(not gone, f'{key} missing from the download: {gone}')
    gone = sorted(set(old) - set(new))
    require(not gone, f'Columns missing from the download: {gone}')
    # The same rows on both sides, so a new year cannot make up for values lost in older ones.
    old = old.set_index(keys)
    new = new.set_index(keys).reindex(old.index)
    for column in old:
        before, after = old[column].notna().sum(), (old[column].notna() & new[column].notna()).sum()
        require(after >= before * (1 - settings.MAX_FILLED_DROP), f'{column} lost values: {before} filled before, {after} now')
        # One blank year is only 4% of a column, but it can be the year the dashboards show.
        kept = (old[column].notna() & new[column].notna()).groupby(level=keys[1]).sum()
        had = old[column].notna().groupby(level=keys[1]).sum()
        blank = list(had.index[(had >= settings.MIN_YEAR_VALUES) & (kept < had * (1 - settings.MAX_YEAR_DROP))])
        require(not blank, f'{column} lost most of its values in {blank}')
    # Count the values that changed a lot, among those filled in both files.
    for column in old.select_dtypes('number'):
        both = old[column].notna() & new[column].notna()
        moved = ((new[column] - old[column]).abs() > settings.MOVED_BY * old[column].abs())[both].sum()
        require(moved <= settings.MAX_MOVED * both.sum(),
                f'{column} moved by more than {settings.MOVED_BY:.0%} in {moved} of {both.sum()} values')
