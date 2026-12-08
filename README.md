# KGB

Нийлүүлэгчийн гэрээний мэдлэгийн сан (knowledge base). Гэрээнүүдээ (скан хийсэн PDF ч болно) оруулаад энгийн үгээр хайхад дараах асуултад хариулна: **"Энэ бараа аль нэг гэрээнд орсон уу? Хэнтэй, ямар үнээр, гэрээ одоо хүчинтэй юу?"**

- Гэрээ доторх бараа бүрийг нэр, код, үнэ, НӨАТ, нийлүүлэгч, гэрээний хугацаа, эх хуудастай нь тусад нь бүртгэнэ.
- Монгол кириллээр өөрийн үгээр хайна: keyword болон утгаар (semantic) хайлтыг нэгтгэж хамгийн тохирохыг нь эхэнд гаргана.
- Хугацаа нь дууссан гэрээг хайлтаас хасаж болно.
- Нэг PDF-ийг дахин оруулахад юу ч өөрчлөгдөхгүй, зардал гарахгүй.

Бүгд HTTP API хэлбэрээр Docker container дотор ажиллана; browser-оос `/docs` хуудсаар шууд туршиж болно.

## Шаардлага

- Docker болон Docker Compose
- OpenAI API key (утгаар хайх болон шинэ PDF оруулахад хэрэгтэй)

## Суулгах

**1. Repository-г татаж `.env` үүсгэнэ:**

```bash
git clone <repo-url> kgb && cd kgb
cp .env.example .env
```

`.env` дотор дор хаяж `OPENAI_API_KEY`-г бөглөнө. Оффисын сүлжээнд нээх бол `KGB_API_KEY`-г бас тохируулна (тэгвэл бүх request `X-API-Key` header шаардана).

**2. Data бэлтгэнэ.** Container-ийн image-д зөвхөн код байна; data нь host дээрх `./data` хавтсанд байж, container руу mount хийгдэнэ. Хоёр сонголт бий:

- **Бэлэн data-тай (санал болгох):** гэрээнүүдийг ingest хийсэн машин дээр `uv run python -m kgb.bundle` ажиллуулбал `dist/kgb-data-<time>.tar.gz` гарна. Үүнийг server руу хуулаад задална:

  ```bash
  scp kgb-data-<time>.tar.gz <server>:<checkout>/        # өөрийн машинаас
  docker compose down                                    # container ажиллаж байвал эхлээд зогсооно
  if [ -e data ]; then mv -T data "data.old-$(date +%Y%m%d-%H%M%S)"; fi && [ ! -e data ] && tar -xzf kgb-data-<time>.tar.gz
  ```

  Хуучин `data/` байвал `data.old-<time>/` болж хадгалагдана; шинэ data ажилласны дараа устгаж болно. Archive дотор гэрээнүүд байгаа тул **хэзээ ч git-д commit хийж болохгүй** (repository public).

- **Хоосноос эхлэх:** `mkdir data` хийгээд container асаасны дараа PDF-үүдээ API-аар нэг нэгээр нь upload хийнэ (доороос үзнэ үү).

**3. Container-ийг асаана:**

```bash
docker compose up -d --build
```

API `http://<server>:8000` дээр ажиллана.

## Шалгах

```bash
docker compose ps                     # STATUS "healthy" байх ёстой
curl -s localhost:8000/health         # баримт, барааны тоо (bundle-ийн manifest-тэй таарах ёстой)
docker compose logs -f api            # log харах
```

Хоосноос эхэлсэн бол эхний PDF орох хүртэл `unhealthy` харагдана, энэ хэвийн.

Browser-оос `http://<server>:8000/docs` нээвэл Swagger UI гарна: route бүрийг тэндээс туршиж болно (`KGB_API_KEY` тохируулсан бол **Authorize** товчоор key-ээ оруулна).

## Ашиглах

| Route | Юу хийдэг |
|---|---|
| `GET /search?q=…` | Нэг query-д хамгийн тохирох бараа. Нэмэлт: `mode=hybrid\|keyword\|semantic`, `k=10`, `active_only=true` (хугацаа дууссан гэрээг хасна) |
| `POST /search` | Худалдан авалтын бүтэн жагсаалт нэг дор: `{"queries": ["...", "..."]}` |
| `GET /items/{item_id}` | Нэг бараа, гэрээний хамт |
| `GET /contracts` | Бүх гэрээний жагсаалт |
| `GET /contracts/{doc_id}` | Нэг гэрээ, бүх бараатайгаа |
| `POST /contracts` | Шинэ PDF нэмэх (multipart `file`). ~1 минут болно; өмнө нь орсон PDF бол шууд буцна (`cached: true`) |
| `GET /health` | Төлөв, index дэх тоо |

Жишээ:

```bash
curl -sG localhost:8000/search --data-urlencode "q=хамгаалалтын гутал"
curl -sG localhost:8000/search --data-urlencode "q=муфт" -d active_only=true
curl -s -F "file=@contract.pdf" localhost:8000/contracts
# KGB_API_KEY тохируулсан бол:  -H "X-API-Key: <key>"
```

`hybrid` (default) хамгийн найдвартай. `keyword` mode OpenAI дуудахгүй тул key байхгүй эсвэл OpenAI унасан үед ч ажиллана.

## Тохиргоо

Бүх тохиргоо `.env` файлд. Container доторх data-ийн зам, host (`0.0.0.0`), port 8000 тогтмол тул `.env`-д `KGB_DATA`/`KGB_DB`/`KGB_WORK`/`KGB_API_HOST`/`KGB_API_PORT` байсан ч нөлөөлөхгүй.

| Variable | Default | Хэрэглээ |
|---|---|---|
| `OPENAI_API_KEY` | | Заавал |
| `KGB_API_KEY` | (хоосон) | Тохируулбал request бүр `X-API-Key` header шаардана (`/health`, `/docs`-оос бусад) |
| `KGB_MAX_UPLOAD_MB` | `50` | Upload хийх PDF-ийн дээд хэмжээ |
| `KGB_EMBED_MODEL`, `KGB_EMBED_DIM` | `text-embedding-3-small`, `512` | Bundle-тэй таарах ёстой (`data/BUNDLE.json`-оос шалгана) |
| `KGB_PUBLISH` | `8000` | Host дээрх port; reverse proxy-ийн ард бол `127.0.0.1:8000` |
| `KGB_DATA_DIR` | `./data` | Mount хийх host хавтас |
| `KGB_UID`, `KGB_GID` | `data/`-ийн эзэмшигч | Container-ийг өөр user-ээр ажиллуулах бол л тохируулна |

`.env` өөрчилсний дараа `docker compose up -d` дахин ажиллуулна.

## Өдөр тутмын командууд

```bash
docker compose up -d --build          # асаах / код шинэчилсний дараа (git pull) дахин build хийх
docker compose down                   # зогсоох
docker compose restart api            # дахин эхлүүлэх
docker compose logs -f api            # log
docker compose exec api kgb-entrypoint python -m kgb.ingest --reindex                  # index-ийг data/work-оос дахин бүтээх (OpenAI-гүй)
docker compose exec api kgb-entrypoint python -m kgb.search --mode keyword "муфт 20"   # container дотроос хайлт турших
```

Container дотор команд ажиллуулахдаа `kgb-entrypoint` угтварыг үргэлж хэрэглэнэ: үгүй бол root-оор ажиллаж, API бичиж чадахгүй файлууд `data/` дотор үлдэж болзошгүй.

**Backup:** `data/work/` хавтсыг хадгалж байхад хангалттай: бүх уншсан үр дүн тэнд байгаа бөгөөд index-ийг `--reindex`-ээр үнэгүй сэргээнэ.

## Асуудал гарвал

| Шинж тэмдэг | Шалтгаан, засах арга |
|---|---|
| `unhealthy` | Container-ийн харж буй index хоосон. Ихэнхдээ буруу хавтас mount хийгдсэн: `KGB_DATA_DIR`, `data/kgb.sqlite` байгаа эсэхийг шалгана |
| Container асаад шууд зогсоно, log-д "not writable" | `data/` дотор бичих эрхгүй зам байна. Host дээр: `sudo chown -R "$(id -u):$(id -g)" data` |
| Хайлт 503 буцаана | OpenAI-тай холбогдож чадсангүй (key буруу эсвэл сүлжээ). `mode=keyword` ашиглах, `OPENAI_API_KEY`-г шалгах |
| Upload 413 буцаана | PDF `KGB_MAX_UPLOAD_MB`-ээс том |
| Хайлтын үр дүн хачин | `KGB_EMBED_MODEL`/`KGB_EMBED_DIM` bundle-тэй таарахгүй байж магадгүй (`data/BUNDLE.json`) |

## License

GNU General Public License v3.0. [LICENSE](LICENSE)-ийг үзнэ үү.
