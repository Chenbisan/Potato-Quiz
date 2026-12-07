# Sorting brief: move existing questions into a family's new categories

A trivia game is splitting one broad category into a family of sub-categories. Read `in_<family>.jsonl` (one bank
question per line: id, cat, tier, q, a, optional also). For each line decide its best home category from the list for
your family below. Use the category a player who picks that category would expect the question in. If none fits
clearly better than General, keep General. Don't rewrite questions.

Write `out_<family>.jsonl`, one line per input line, same order:
{"id": "...", "cat": "<new home>"}
Optionally add "also": ["<cat>", ...] with at most 2 other categories from the same list it clearly fits too (e.g. a
Norse creature: home cat_myth_norse, also cat_myth_creatures). Keep any existing "also" values that aren't the new home.

Also write `flags_<family>.txt` listing ids of questions that look wrong for the whole family (belong in another
family entirely) or factually dubious, one per line with a few words why. Don't change them.

Final reply: counts per category and the number of flags.

## space (home now cat_space "General")
cat_space (General, anything mixed or about space science broadly), cat_space_planets (Planets & Moons, incl. dwarf
planets, asteroids, comets), cat_space_stars (Stars & Galaxies, incl. the Sun, black holes, cosmology),
cat_space_missions (Missions & Exploration: probes, rovers, telescopes, space stations, agencies' programs),
cat_space_astronauts (Astronauts: people who flew, spacewalks, life in space), cat_space_rockets (Rockets & Space
Companies: launch vehicles, SpaceX/Blue Origin, launch sites), cat_space_sky (Night Sky & Stargazing: constellations,
eclipses, meteor showers, observing, what you see from Earth).

## net (cat_memes "Memes" and cat_pop_creators "Influencers & YouTubers")
cat_memes (Memes: image macros, meme formats, reaction images, copypasta, the meme itself), cat_net_viral (Viral
Moments: one-off viral videos, events, challenges outside TikTok, internet incidents), cat_net_tiktok (TikTok &
Trends: TikTok sounds, dances, trends, Vine), cat_net_streaming (Twitch & Streaming: streamers, Twitch, Kick, live
events, VTubers), cat_net_communities (Online Communities & Slang: Reddit, 4chan, Discord, forums, internet slang and
acronyms, platforms' culture), cat_pop_creators (Influencers & YouTubers: YouTubers, influencers, creator careers).
Questions currently in cat_pop_creators normally stay there unless clearly a streamer (→ cat_net_streaming).

## myth (home now cat_general_myths "General")
cat_general_myths (General: mixed, comparative, or myth-adjacent things like popular misconceptions if any),
cat_myth_greek (Greek & Roman), cat_myth_norse (Norse), cat_myth_egypt (Egyptian), cat_myth_asia (Asian Myths: Chinese,
Japanese, Hindu, Korean, Southeast Asian…), cat_myth_folklore (Folklore & Fairy Tales: European and world folk tales,
fairy tales, urban legends, Celtic, Slavic, African, Native American traditions), cat_myth_creatures (Creatures &
Cryptids: Bigfoot, Nessie, dragons, vampires, monsters across cultures), cat_myth_legends (Heroes & Legends: Arthur,
Robin Hood, Gilgamesh, epic heroes outside Greek/Norse). Prefer the culture category for a culture's gods and heroes.

## fash (home now cat_general_fashion "General")
cat_general_fashion (General: mixed, fashion history broadly, fabrics, clothing terms, retail), cat_fash_designers
(Designers & Fashion Houses: designers, couture houses, luxury brands, their logos and founders), cat_fash_models
(Models & Runways: models, fashion weeks, shows, the Met Gala, magazines and editors), cat_fash_street (Streetwear &
Sneakers: sneakers, streetwear brands, drops, hype culture), cat_fash_trends (Trends & Iconic Looks: decade styles,
subcultures, famous outfits), cat_fash_beauty (Makeup, Skincare & Hair: cosmetics, skincare, fragrance, hairstyles,
barbering, nails), cat_fash_accessories (Jewelry, Bags & Accessories: jewellery, gems, watches, bags, shoes other than
sneakers, hats, eyewear).
Lines whose `cat` is not cat_general_fashion are homed elsewhere and only list fashion in `also`: keep their `cat`
unchanged, and in `also` replace cat_general_fashion with the best specific fashion category (or keep it if none fits).

## tab (home now cat_general_games "General")
cat_general_games (General: mixed, party games, game shows' games, gaming history broadly), cat_tab_board (Board
Games), cat_tab_cards (Card Games & Poker: standard-deck games, poker, casino card games, Uno and similar),
cat_tab_tcg (Trading Card Games: Magic, Pokémon TCG, Yu-Gi-Oh!, collectible card games), cat_tab_rpg (Tabletop RPGs &
Wargames: D&D, Warhammer, miniatures), cat_tab_classic (Chess & Classic Games: chess, go, backgammon, mahjong, dominoes,
draughts, traditional games), cat_tab_puzzles (Puzzles & Word Games: crosswords, sudoku, Wordle, Rubik's Cube, jigsaws,
riddles), cat_tab_toys (LEGO & Toys), cat_tab_crafts (Crafts & Collecting: knitting, sewing, model kits, stamps,
coins, trading cards as collectibles).
Lines whose `cat` is not cat_general_games are homed elsewhere and only list games in `also`: keep their `cat`
unchanged, and in `also` replace cat_general_games with the best specific tabletop category (or keep it if none fits).
Video-game questions stay out of this family.

## crime (no old home: tag existing questions from neighbouring families)
Categories: cat_crime_general (General), cat_crime_heists (Heists & Cons), cat_crime_mysteries (Unsolved Mysteries:
places, objects, disappearances of ships or planes, unexplained phenomena), cat_crime_spies (Spies & Espionage),
cat_crime_hoaxes (Hoaxes & Forgeries), cat_crime_forensics (Forensics & Detectives: forensic science, real agencies and
detectives, prisons), cat_crime_outlaws (Outlaws & Gangsters: historical outlaws, pirates, gangsters as public figures).
Input lines come from TV, books, history and people categories. **Never change `cat`.** Most lines don't belong:
write an output line only for a question that is clearly about real-world crime, spying or a mystery in the sense
above, adding one crime category to `also` (keep every existing `also` value). Fiction (crime TV shows, detective
novels) does not belong. The family rule is binding: never tag a question centred on a murder, serial killer, a
private person's crime or tragedy, an assassination, an execution or partisan politics, even if it fits a category.
