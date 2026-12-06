"""Memorable namespace handles: "blue-raccoon", "grumpy-teapot"; "-2" on a clash.

A handle is an adjective and a noun. Nouns are animals and everyday things
(furniture, kitchen tools, machine parts, odds and ends). Adjectives include
negative ones on purpose ("rusty-gear" sticks in the mind as well as
"brave-lion"), and the days of the week ("friday-kettle").
"""

import secrets
from collections.abc import Callable, Sequence

# Plain lowercase words, nice and not so nice, and the days of the week.
ADJECTIVES = (
    "able", "amber", "ancient", "angry", "aqua", "autumn", "awkward", "bent", "bitter", "blue",
    "bold", "bossy", "bouncy", "brave", "breezy", "bright", "brisk", "broken", "bumpy", "busy",
    "calm", "candid", "cheerful", "chunky", "clever", "cloudy", "clumsy", "cool", "cosmic",
    "cozy", "cracked", "cranky", "creaky", "creepy", "crisp", "crooked", "curious", "dapper",
    "daring", "dawn", "deep", "dented", "dizzy", "dull", "dusty", "eager", "early", "easy",
    "fair", "fancy", "fast", "fearless", "fizzy", "fluffy", "foggy", "friday", "frisky",
    "frosty", "fussy", "fuzzy", "gentle", "giant", "giddy", "glad", "gloomy", "golden", "grand",
    "greasy", "greedy", "green", "grim", "grouchy", "grumpy", "happy", "hardy", "hasty",
    "hollow", "honest", "humble", "icy", "itchy", "jazzy", "jolly", "jumpy", "keen", "kind",
    "lanky", "lazy", "leaky", "lively", "lonely", "loose", "lucky", "lumpy", "magic", "mellow",
    "merry", "messy", "mighty", "misty", "modest", "monday", "moody", "muddy", "neat",
    "nervous", "nifty", "nimble", "noble", "noisy", "nosy", "orange", "patient", "picky",
    "plain", "plucky", "polite", "proud", "purple", "quick", "quiet", "quirky", "rapid", "red",
    "rosy", "round", "rowdy", "royal", "rustic", "rusty", "salty", "sandy", "saturday",
    "scruffy", "shabby", "shaky", "shiny", "silent", "silly", "silver", "simple", "sleepy",
    "sloppy", "smart", "smelly", "snappy", "sneaky", "snowy", "soft", "soggy", "solid", "sour",
    "spicy", "spiky", "squeaky", "stale", "sticky", "stubborn", "sturdy", "sulky", "sunday",
    "sunny", "super", "swift", "tall", "tangled", "thursday", "tidy", "tiny", "tipsy", "tired",
    "tricky", "true", "tuesday", "velvet", "vivid", "wacky", "warm", "weary", "wednesday",
    "weird", "wild", "windy", "wise", "witty", "wobbly", "worried", "wrinkly", "yellow",
    "young", "zany", "zesty",
)

# Animals and other creatures.
ANIMALS = (
    "alpaca", "ant", "armadillo", "badger", "bat", "bear", "beaver", "bee", "beetle", "bison",
    "boar", "buffalo", "buzzard", "camel", "caribou", "cat", "cheetah", "chicken", "chipmunk",
    "cobra", "cougar", "cow", "crab", "crane", "cricket", "crow", "deer", "dingo", "dog",
    "dolphin", "donkey", "dove", "duck", "eagle", "eel", "elk", "falcon", "ferret", "finch",
    "flamingo", "fox", "frog", "gazelle", "gecko", "goat", "goose", "gopher", "gorilla",
    "hamster", "hare", "hawk", "hedgehog", "heron", "hippo", "hornet", "horse", "hyena", "ibis",
    "iguana", "jackal", "jaguar", "jellyfish", "kangaroo", "koala", "ladybug", "lemur",
    "leopard", "lion", "lizard", "llama", "lobster", "lynx", "macaw", "magpie", "mantis",
    "marmot", "meerkat", "mole", "moose", "mosquito", "mouse", "mule", "narwhal", "newt",
    "octopus", "ostrich", "otter", "owl", "oyster", "panda", "panther", "parrot", "pelican",
    "penguin", "pigeon", "platypus", "porcupine", "puffin", "puma", "quail", "rabbit",
    "raccoon", "raven", "rhino", "salmon", "scorpion", "seal", "shark", "sheep", "skunk",
    "sloth", "slug", "snail", "sparrow", "spider", "squid", "stork", "swan", "tapir", "termite",
    "tiger", "toad", "toucan", "turtle", "vulture", "walrus", "wasp", "weasel", "whale", "wolf",
    "wombat", "yak", "zebra",
)

# Furniture, kitchen tools, machine parts, everyday objects.
THINGS = (
    "anchor", "anvil", "armchair", "axle", "balloon", "basket", "bearing", "bell", "bench",
    "blender", "bolt", "bookshelf", "bowl", "bucket", "button", "cabinet", "cam", "candle",
    "chain", "chair", "clamp", "clock", "cog", "colander", "compass", "couch", "cradle",
    "crank", "cup", "cupboard", "desk", "drawer", "dresser", "drum", "envelope", "feather",
    "flute", "fork", "futon", "gasket", "gear", "globe", "grater", "hammer", "hammock",
    "helmet", "hinge", "kettle", "kite", "ladder", "ladle", "lamp", "lantern", "lever",
    "magnet", "mattress", "mirror", "mixer", "mug", "nut", "ottoman", "oven", "paddle", "pan",
    "peeler", "pencil", "pillow", "piston", "plate", "pot", "pulley", "ratchet", "rivet",
    "rocket", "rope", "rug", "saucepan", "scissors", "screw", "shaft", "shelf", "skillet",
    "sock", "sofa", "spatula", "spoon", "spring", "sprocket", "stool", "suitcase", "table",
    "teapot", "toaster", "tray", "trumpet", "tuba", "umbrella", "valve", "wagon", "wardrobe",
    "washer", "whisk", "whistle", "wok", "wrench",
)

NOUNS = ANIMALS + THINGS

Chooser = Callable[[Sequence[str]], str]


def new_handle(taken: set[str], choose: Chooser = secrets.choice) -> str:
    """A random adjective-noun; on a clash with ``taken`` append "-2", "-3", ..."""
    base = f"{choose(ADJECTIVES)}-{choose(NOUNS)}"
    handle, n = base, 1
    while handle in taken:
        n += 1
        handle = f"{base}-{n}"
    return handle
