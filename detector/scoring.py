import re

# ---- Tunable thresholds (edit here; nothing else in the project hard-codes them) ----
FAKE_THRESHOLD = 60            # score >= this is shown as "Likely fake"
RATIO_MIN_FOLLOWING = 200      # only judge the follower ratio above this many followings
RATIO_LIMIT = 0.1              # followers / following below this is suspicious
NO_FOLLOWER_MIN_FOLLOWING = 50
BIG_FOLLOWING = 1000           # "large following" for the almost-no-content rule
FEW_POSTS = 3
DIGIT_SHARE_LIMIT = 0.4        # share of digits in the username

SPAM_WORDS = [
    'giveaway', 'dm for', 'crypto', 'forex', 'earn money', 'click link',
    'free followers', 'investment', 'whatsapp', 'promo', 'cashapp',
    'make money', 'sugar', 'onlyfans', 'telegram',
]


def verdict_for(score):
    return 'Likely fake' if score >= FAKE_THRESHOLD else 'Looks authentic'


def score_profile(username, bio, followers, following, posts):
    """Rule-based suspicion score.

    Returns (score 0-100, reasons[list of str], factors[list of {label, points}]).
    """
    factors = []

    def add(points, label):
        factors.append({'label': label, 'points': points})

    # Follower / following ratio
    if following > RATIO_MIN_FOLLOWING and followers / following < RATIO_LIMIT:
        add(25, 'Follows many accounts but has very few followers')
    elif followers == 0 and following > NO_FOLLOWER_MIN_FOLLOWING:
        add(20, 'No followers but follows many accounts')

    # Activity
    if posts == 0:
        add(20, 'No posts')
    elif posts < FEW_POSTS and followers > BIG_FOLLOWING:
        add(15, 'Large following with almost no content')

    # Username patterns
    if username:
        digits = sum(c.isdigit() for c in username)
        if digits / len(username) > DIGIT_SHARE_LIMIT:
            add(15, 'Username is mostly digits')
        if re.search(r'\d{4,}$', username):
            add(10, 'Username ends in a long number string')

    # Bio checks
    bio_l = bio.lower()
    if not bio.strip():
        add(10, 'Empty bio')
    if any(w in bio_l for w in SPAM_WORDS):
        add(20, 'Bio contains spam-like keywords')
    if re.search(r'https?://|www\.|bit\.ly', bio_l):
        add(10, 'Bio contains a link')

    score = min(sum(f['points'] for f in factors), 100)
    return score, [f['label'] for f in factors], factors
