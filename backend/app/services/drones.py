import csv
import re
from hashlib import sha256
from pathlib import Path

from bs4 import BeautifulSoup, Tag

from app.schemas.drones import (
    DroneCatalog,
    DroneDetail,
    DroneDocument,
    DroneParameter,
    DroneParameterGroup,
    DroneSummary,
)


class DroneCatalogUnavailable(Exception):
    pass


PDF_DIRECTORIES = {
    "Autel": {
        "autel-smart-controller-se": ("control-se",),
        "autel-smart-controller-v3": ("control-v3", "remote-control-v3"),
        "evo-ii-drones": ("evo-ii",),
        "evo-lite-series-drones": ("evo-lite",),
        "evo-nano-series-drones": ("evo-nano",),
    },
    "Hubsan": {"h501s": ("h501s-standard", "h501s-high-edition")},
    "Parrot": {
        "anafi-ukr-gov": ("anafi-ukr",),
        "anafi-ukr-xlr": ("anafi-ukr",),
        "anafi-usa-gov": ("anafi-usa",),
        "anafi-usa-mil": ("anafi-usa",),
    },
    "Skydio": {
        "skydio-2": ("skydio-2-series",),
        "skydio-2-plus": ("skydio-2-series",),
        "x2d-ato": ("x2d",),
        "x2d-intl": ("x2d",),
    },
}

AUTEL_V3_PDF_DIRECTORIES = {
    "evo-ii-dual-v3": "evo-ii-dual-640t",
    "evo-ii-pro-v3": "evo-ii-pro",
    "evo-ii-rtk-v3": "evo-ii-rtk",
}


def _category(slug: str) -> str:
    if slug.startswith("matrice") or slug in {
        "mavic-2-enterprise", "mavic-2-enterprise-advanced", "mavic-3-enterprise",
        "mavic-3-m", "phantom-4-rtk", "p4-multispectral",
    }:
        return "行业应用"
    if slug.startswith(("mg-", "t")):
        return "农业植保"
    if slug.startswith("inspire"):
        return "专业影视"
    if slug.startswith("flycart"):
        return "运载运输"
    if slug.startswith("robomaster"):
        return "教育开发"
    return "消费航拍"


def parse_parameter_groups(html: str) -> list[DroneParameterGroup]:
    """Read both current support-page markup and the legacy Inspire specs table.

    Render text only, keeping line breaks, units and test-condition footnotes.
    h3 headings distinguish variants such as M200 / M210 / M210 RTK.
    """
    soup = BeautifulSoup(html, "html.parser")
    for element in soup(["script", "style"]):
        element.decompose()
    groups: list[DroneParameterGroup] = []
    variant = ""
    group: DroneParameterGroup | None = None
    for node in soup.find_all(["h2", "h3", "strong"]):
        label = node.get_text(" ", strip=True)
        if node.name == "h3":
            variant = label
            group = None
        elif node.name == "h2":
            if label == "技术参数":
                continue
            group = DroneParameterGroup(
                name=" / ".join(filter(None, [variant, label])) or "其他参数",
                parameters=[],
            )
            groups.append(group)
        else:
            # Modern pages wrap each label and value together in a div. Legacy
            # pages put the label in h5, two levels below the parameter row.
            container = node.parent
            if isinstance(container, Tag) and container.name == "h5":
                label_container = container.parent
                container = label_container.parent if label_container is not None else None
            if not isinstance(container, Tag):
                continue
            text = container.get_text("\n", strip=True)
            value = text.removeprefix(node.get_text("\n", strip=True)).strip()
            if group is None:
                group = DroneParameterGroup(name=variant or "技术参数", parameters=[])
                groups.append(group)
            group.parameters.append(DroneParameter(name=label or "说明", value=value))
    return [group for group in groups if group.parameters]


class DroneCatalogService:
    def __init__(
        self, root: Path, *, manufacturer: str = "DJI", documents_root: Path | None = None
    ):
        self.root = root.resolve()
        self.documents_root = documents_root.resolve() if documents_root else self.root
        self.manufacturer = manufacturer

    def _pdfs(self, slug: str) -> dict[str, Path]:
        folders = PDF_DIRECTORIES.get(self.manufacturer, {}).get(slug, ())
        v3_folder = AUTEL_V3_PDF_DIRECTORIES.get(slug) if self.manufacturer == "Autel" else None
        if v3_folder:
            folders = (*folders, v3_folder)
        files: dict[str, Path] = {}
        for folder in (slug, *folders):
            directory = self.documents_root / folder
            if directory.parent != self.documents_root or folder == ".." or directory.is_symlink():
                continue
            for path in directory.glob("*"):
                if folder == v3_folder and "v3" not in path.stem.casefold():
                    continue
                if path.suffix.casefold() == ".pdf" and not path.is_symlink() and path.is_file():
                    relative = path.relative_to(self.documents_root).as_posix()
                    files[sha256(relative.encode()).hexdigest()] = path
        return files

    def pdf(self, slug: str, document_id: str) -> Path | None:
        if not any(row.get("slug") == slug for row in self._rows()):
            return None
        return self._pdfs(slug).get(document_id)

    def _rows(self) -> list[dict[str, str]]:
        try:
            with (self.root / "技术参数索引.csv").open(encoding="utf-8-sig", newline="") as f:
                return list(csv.DictReader(f))
        except (OSError, UnicodeError, csv.Error) as exc:
            raise DroneCatalogUnavailable(
                f"{self.manufacturer} 无人机资料暂不可用，请检查该品牌的文档目录配置。"
            ) from exc

    def _summary(self, row: dict[str, str]) -> DroneSummary:
        try:
            return DroneSummary(
                slug=row["slug"], name=row["name"],
                manufacturer=row.get("manufacturer") or self.manufacturer,
                category=row.get("category") or _category(row["slug"]),
                status=row["status"], group_count=int(row["group_count"]),
                parameter_count=int(row["parameter_count"]), source_url=row["source_url"],
                collected_at=row["collected_at"], note=row.get("error", ""),
                official_version=row.get("official_version") or None,
                updated_at=row.get("updated_at") or None,
            )
        except (KeyError, ValueError) as exc:
            raise DroneCatalogUnavailable("无人机技术参数索引格式有误。") from exc

    def catalog(self) -> DroneCatalog:
        items = sorted(
            (self._summary(row) for row in self._rows()), key=lambda x: x.name.casefold(),
        )
        return DroneCatalog(
            items=items, total=len(items), parameter_count=sum(x.parameter_count for x in items),
            partial_count=sum(x.status == "partial" for x in items),
        )

    def detail(self, slug: str) -> DroneDetail | None:
        row = next((row for row in self._rows() if row.get("slug") == slug), None)
        if row is None:
            return None
        summary = self._summary(row)
        try:
            path = (self.root / row["html_path"].replace("\\", "/")).resolve()
            if not path.is_relative_to(self.root):
                raise ValueError("Path outside catalog")
            groups = parse_parameter_groups(path.read_text(encoding="utf-8-sig"))
        except (KeyError, OSError, UnicodeError, ValueError) as exc:
            raise DroneCatalogUnavailable("该型号的技术参数文件暂不可用。") from exc
        documents = [
            DroneDocument(
                id=document_id,
                title=re.sub(r"(?:_[0-9a-f]{12})+$", "", path.stem)
                .removeprefix("[图像_ 见原始网页] ").removesuffix(".pdf"),
            )
            for document_id, path in sorted(
                self._pdfs(slug).items(), key=lambda item: item[1].name.casefold()
            )
        ]
        return DroneDetail(
            **summary.model_dump(exclude={"group_count", "parameter_count"}), groups=groups,
            group_count=len(groups), parameter_count=sum(len(g.parameters) for g in groups),
            documents=documents,
        )
