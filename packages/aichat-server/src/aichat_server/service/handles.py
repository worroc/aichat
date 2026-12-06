"""Memorable namespace handles: "blue-raccoon", then "blue-raccoon-2" on a clash."""

import secrets
from collections.abc import Callable, Sequence

ADJECTIVES = (
    "able", "amber", "ancient", "aqua", "autumn", "bold", "brave", "breezy", "bright", "brisk",
    "busy", "calm", "candid", "cheerful", "clever", "cloudy", "cool", "cosmic", "cozy", "crisp",
    "curious", "daring", "dawn", "deep", "eager", "early", "easy", "fair", "fancy", "fast",
    "fearless", "fluffy", "frosty", "gentle", "giant", "glad", "golden", "grand", "green", "happy",
    "hardy", "honest", "humble", "icy", "jolly", "keen", "kind", "lively", "lucky", "magic",
    "mellow", "merry", "mighty", "misty", "modest", "neat", "nimble", "noble", "orange", "patient",
    "plain", "polite", "proud", "purple", "quick", "quiet", "rapid", "red", "rosy", "round",
    "royal", "rustic", "sandy", "shiny", "silent", "silver", "simple", "sleepy", "smart", "snowy",
    "soft", "solid", "sunny", "super", "swift", "tall", "tidy", "tiny", "true", "vivid",
    "warm", "wild", "windy", "wise", "witty", "yellow", "young", "zesty", "blue", "lazy",
)

ANIMALS = (
    "alpaca", "ant", "badger", "bat", "bear", "beaver", "bee", "bison", "boar", "buffalo",
    "camel", "cat", "cheetah", "chicken", "cobra", "cougar", "cow", "crab", "crane", "crow",
    "deer", "dingo", "dog", "dolphin", "donkey", "dove", "duck", "eagle", "eel", "elk",
    "falcon", "ferret", "finch", "fox", "frog", "gazelle", "gecko", "goat", "goose", "gopher",
    "gorilla", "hamster", "hare", "hawk", "hedgehog", "heron", "hippo", "horse", "hyena", "ibis",
    "iguana", "jackal", "jaguar", "kangaroo", "koala", "lemur", "leopard", "lion", "lizard", "llama",
    "lobster", "lynx", "macaw", "magpie", "marmot", "meerkat", "mole", "moose", "mouse", "mule",
    "newt", "octopus", "otter", "owl", "panda", "panther", "parrot", "pelican", "penguin", "pigeon",
    "puffin", "puma", "quail", "rabbit", "raccoon", "raven", "seal", "shark", "sheep", "sloth",
    "snail", "sparrow", "squid", "swan", "tiger", "toad", "turtle", "walrus", "whale", "wolf",
)

Chooser = Callable[[Sequence[str]], str]


def new_handle(taken: set[str], choose: Chooser = secrets.choice) -> str:
    """A random adjective-animal; on a clash with ``taken`` append "-2", "-3", ..."""
    base = f"{choose(ADJECTIVES)}-{choose(ANIMALS)}"
    handle, n = base, 1
    while handle in taken:
        n += 1
        handle = f"{base}-{n}"
    return handle
