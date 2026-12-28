#!/bin/sh
# Fetch the corpus and lexical inputs listed in THIRD_PARTY.md.
# Wikimedia's "latest" dump URLs change. The counts used the 2026-12-01
# ckbwiki and kuwiki dumps, so use their dated URLs here.
set -eu

root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
data_dir="$root/data"
mode=all

usage() {
    printf '%s\n' 'Usage: rules/fetch.sh [--data-dir DIR] [--dictionaries-only | --check-corpora]'
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --data-dir)
            if [ "$#" -lt 2 ] || [ -z "$2" ]; then usage >&2; exit 2; fi
            data_dir=$2
            shift 2
            ;;
        --dictionaries-only) mode=dictionaries; shift ;;
        --check-corpora) mode=check; shift ;;
        --help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

request() {
    # Ignore user curl configuration. All requests are anonymous HTTPS reads.
    curl -q --fail --silent --show-error --location --proto '=https' \
        --proto-redir '=https' --retry 2 --connect-timeout 20 "$@"
}

verify() {
    if command -v sha256sum >/dev/null 2>&1; then
        sum=$(sha256sum < "$1")
    else
        sum=$(shasum -a 256 < "$1")
    fi
    if [ "${sum%% *}" != "$2" ]; then
        printf 'SHA-256 mismatch for %s. Expected %s; got %s.\n' "$3" "$2" "${sum%% *}" >&2
        exit 1
    fi
}

fetch() {
    destination="$data_dir/$1"
    if [ "$mode" = check ]; then
        request --head --output /dev/null --write-out "%{http_code} $1\n" "$3"
        return
    fi
    if [ -f "$destination" ]; then
        verify "$destination" "$2" "$destination"
        printf 'Verified existing %s\n' "$destination"
        return
    fi
    case "$3" in
        spylls/*)
            if [ ! -f "$staging/spylls.whl" ]; then
                request --output "$staging/spylls.whl" "$spylls"
                verify "$staging/spylls.whl" \
                    0c7fa4b66615f390bd12fd37939b85934c012309fd3cce8584844c54270b7776 spylls-0.1.7
            fi
            unzip -p "$staging/spylls.whl" "$3" > "$staging/download"
            ;;
        *) request --output "$staging/download" "$3" ;;
    esac
    verify "$staging/download" "$2" "$destination"
    mv "$staging/download" "$destination"
    printf 'Fetched %s\n' "$destination"
}

fetch_manifest() {
    while read -r destination_name checksum source; do
        fetch "$destination_name" "$checksum" "$source"
    done
}

if [ "$mode" != check ]; then
    mkdir -p "$data_dir/inputs"
    staging=$(mktemp -d "$data_dir/.fetch.XXXXXXXX")
    trap 'rm -rf -- "$staging"' EXIT
    trap 'exit 1' HUP INT TERM

    raw=https://raw.githubusercontent.com
    kurdish=$raw/sinaahmadi/KurdishHunspell/88131d6878ef7fa3ee114aa554adc385ff85b44c
    frequency=$raw/hermitdave/FrequencyWords/525f9b560de45753a5ea01069454e72e9aa541c6/content/2018
    german=$raw/LibreOffice/dictionaries/31bc2a1104a1cd175f900902f994c76dea35c763/de
    wooorm=$raw/wooorm/dictionaries/0151f09eae7582117f64c4ccfd32d84d6387a3c0/dictionaries
    spylls=https://files.pythonhosted.org/packages/cd/19/ce6fcb4b86e188983bcfc1f84e4ac6f3038ca8d68b6d70a678cdc566f66c/spylls-0.1.7-py2.py3-none-any.whl

    fetch_manifest <<EOF
inputs/ar.dic 2a3e5367f61c1583734db9d66734f5603e6be5c2d227cf5c5cd7e4ca586e34fe $raw/LibreOffice/dictionaries/951bb429a4d846699b02e7adb4fc6fca128c6bae/ar/ar.dic
inputs/ckb-Arab.aff c97a85221414ca3910607b3c0622ad2c3709a7fceee630abeb4f2320e98bf820 $kurdish/ckb/ckb-Arab.aff
inputs/ckb-Arab.dic 7120832507bbf2730525348a331a3245bf867f5d3db5ecbdd430b4c1120d47be $kurdish/ckb/ckb-Arab.dic
inputs/ckb-titles.gz 60bf03023697aeb8801ecc8e11404398cea0f81a0d11dc1b17e6c5f4112369e5 https://dumps.wikimedia.org/ckbwiki/20261201/ckbwiki-20261201-all-titles-in-ns0.gz
inputs/kmr-Latn.aff cbb36a8d58182c24114316cdb74014ce15610cda76bd64239486e41b822ae87c $kurdish/kmr/kmr-Latn.aff
inputs/kmr-Latn.dic 5ddce75891052a63885ebba3183756aece9835b18580bc1edcdfdb87d9192b5e $kurdish/kmr/kmr-Latn.dic
inputs/kuwiktionary-20261201.xml.bz2 4aca232327932335d9ef75a035a786b41162e0a1e5d903f18408fd9b556ac131 https://dumps.wikimedia.org/kuwiktionary/20261201/kuwiktionary-20261201-pages-articles.xml.bz2
inputs/kuwiki-20261201-titles.gz 6b727a78eb10433f481cfae0e93f962b76cbc9fa45515adf9265d34f3bceb30a https://dumps.wikimedia.org/kuwiki/20261201/kuwiki-20261201-all-titles-in-ns0.gz
inputs/hazm-words.dat e9e212a774beb05c1bfe2fe7646d068e11e093f78696fc23fbbc2baa2b795fe1 $raw/mallahyari/ghalatyab/20f0d1b21e13550c4fcc50421e57e7f2d44af1f1/sources/hazm-words.dat
inputs/de_50k.txt d9e50546fd7e8b6fe6542a2b33c51d1331092b2a3916ec09f80d97856068705b $frequency/de/de_50k.txt
inputs/en_50k.txt 5351ff405b1126ef555791dd4d9798a48e3e9a501a9fc481a9da957752cfb458 $frequency/en/en_50k.txt
inputs/fr_50k.txt f81f7c570b6433764da99aa30f4dfb08d81c5926301377b709af23a13b1f9596 $frequency/fr/fr_50k.txt
inputs/sv_50k.txt 566d0614a54f3c243bca4097c9bb824d46275abff31582157e73c166b7089500 $frequency/sv/sv_50k.txt
inputs/tr_50k.txt 480192844e7fdfe9591bbf0b9cfbb96ed5751cfbba7024fd45d8cb7508e07d5c $frequency/tr/tr_50k.txt
inputs/de_DE_frami.aff 646bf3333ac69c23e9d794533ee5241d6f755c359e8fe10a648f87613743d594 $german/de_DE_frami.aff
inputs/de_DE_frami.dic 4ca3c958b0e5545910999bc246f668840bf8ede3df8e5e6790d05edd5a586c38 $german/de_DE_frami.dic
inputs/fr_FR.aff b1c28792217cdd648a7d61e0c4db66ee7d580b699c53d1ad5538d4a1dc9df9bb $wooorm/fr/index.aff
inputs/fr_FR.dic 2a9e9aec0bd966f1692ed1d0a195f7d069bb122661c54df3f9f3372977553712 $wooorm/fr/index.dic
inputs/tr_TR.aff 6a390c79b054ad427cf9a6bf6de43463953cc1918e7f727e9dd4ebd4f9702f42 $wooorm/tr/index.aff
inputs/tr_TR.dic dc1d8f7724f4aefd117274678de431e4ea1765f2e02e6983b6ca48cbf5a7fc7c $wooorm/tr/index.dic
inputs/en_US.aff 99e31aec1b48984dc0257b4c8d672fbd6a20e0d205d435155fce7ecf50638308 spylls/hunspell/data/en/en_US.aff
inputs/en_US.dic f0b1a234bd178bdd01875b2a392a9647f888b8fe879f79c52aae62c2759b3647 spylls/hunspell/data/en/en_US.dic
inputs/sv_SE.aff ff8ddb979daa9f128e7489ece5edd666ada7af787933221543b7cecb2b3ed478 spylls/hunspell/data/sv/sv_SE.aff
inputs/sv_SE.dic 8bf485a6b0be30bd901d7acbdc1a8ee9c70471885b476f2e42eeba6fe2959bee spylls/hunspell/data/sv/sv_SE.dic
EOF
fi

if [ "$mode" != dictionaries ]; then
    wiki=https://dumps.wikimedia.org
    fineweb=https://huggingface.co/datasets/HuggingFaceFW/fineweb-2/resolve/af9c13333eb981300149d5ca60a8e9d659b276b9/data

    fetch_manifest <<EOF
ckb-wiki.xml.bz2 708c5b3ca9967957518469eb740ca6cd5e522abde7f3053a6f106d07cf004896 $wiki/ckbwiki/20261201/ckbwiki-20261201-pages-articles.xml.bz2
kmr-wiki.xml.bz2 6644f850853614ef1ba60e33261a09b1f10150d9e7b340c8e12be03c83586166 $wiki/kuwiki/20261201/kuwiki-20261201-pages-articles.xml.bz2
ckb-web.parquet 3ab3414974031e9e561b61af2c356185263dea30929a8044c7367f9eb9c6c9b2 $fineweb/ckb_Arab/train/000_00000.parquet
kmr-web.parquet c8b98c93d93741130b7ab4b98fbd4f4991f625b2efdeadad62d291b5c88ed26d $fineweb/kmr_Latn/train/000_00000.parquet
EOF
fi
