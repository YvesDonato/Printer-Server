from io import BytesIO
from functools import lru_cache
import logging
import os
import re

import httpx
import qrcode
from fastapi import FastAPI, HTTPException, Response
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel
from qrcode.image.styledpil import StyledPilImage
from qrcode.image.styles.colormasks import SolidFillColorMask
from qrcode.image.styles.moduledrawers.pil import RoundedModuleDrawer

app = FastAPI(title="QR Printer API")
logger = logging.getLogger("qr_printer")

INTERNAL_PRINT_URL = os.getenv("INTERNAL_PRINT_URL", "http://nixos:7000/print")

LOGO_VIEWBOX = (970.0, 933.0)
LOGO_FILL = (142, 93, 69, 255)
LOGO_PATHS = (
    """M665.77 909.938C665.77 923.305 679.244 932.398 691.304 926.706C855.998 848.964 970 681.027 970 486.388C970 217.763 752.858 0 485 0C217.142 0 0 217.763 0 486.388C0 684.261 117.822 854.537 286.948 930.506C301.533 937.058 317.452 925.965 317.452 909.938C317.452 854.304 343.389 804.746 383.798 772.761C285.827 740.849 216.977 665.403 216.977 577.415C216.977 547.916 224.715 519.827 238.696 494.315C244.868 483.052 250.505 471.441 255.867 459.724C232.6 464.677 209.318 459.495 193.345 443.477C165.703 415.756 170.421 366.081 203.882 332.524C237.343 298.967 286.876 294.236 314.518 321.957C325.552 333.023 331.43 347.587 332.381 363.228C342.344 356.496 353.033 350.412 364.342 345.058V305.157C364.342 299.917 368.01 295.397 373.126 294.333L404.126 287.885C407.918 287.096 411.019 284.37 412.295 280.704L468.937 117.954C470.482 113.516 474.656 110.543 479.344 110.543H497.181C501.868 110.543 506.043 113.516 507.588 117.954L564.23 280.704C565.506 284.37 568.607 287.096 572.398 287.885L603.399 294.333C608.515 295.397 612.183 299.917 612.183 305.157V346.054C612.183 346.799 612.109 347.531 611.966 348.24C620.975 352.826 629.56 357.886 637.664 363.375C638.587 347.679 644.467 333.058 655.536 321.957C683.178 294.236 732.711 298.967 766.172 332.524C799.633 366.081 804.35 415.756 776.709 443.477C761.339 458.89 739.201 464.271 716.821 460.241C720.759 466.934 724.846 473.532 729.139 479.976C748.569 509.14 759.549 542.277 759.549 577.415C759.549 663.994 692.887 738.428 597.415 771.194C638.971 803.114 665.77 853.387 665.77 909.938Z""",
    """M304.23 909.938C304.23 923.305 290.756 932.398 278.696 926.706C114.002 848.964 0 681.027 0 486.388C0 217.763 217.142 0 485 0C752.858 0 970 217.763 970 486.388C970 684.261 852.178 854.537 683.052 930.506C668.467 937.058 652.548 925.965 652.548 909.938C652.548 854.304 626.611 804.746 586.202 772.761C684.173 740.849 753.023 665.403 753.023 577.415C753.023 547.916 745.285 519.827 731.304 494.315C725.132 483.052 719.495 471.441 714.133 459.724C737.4 464.677 760.682 459.495 776.655 443.477C804.297 415.756 799.579 366.081 766.118 332.524C732.657 298.967 683.124 294.236 655.482 321.957C644.448 333.023 638.57 347.587 637.619 363.228C627.656 356.496 616.967 350.412 605.658 345.058V305.157C605.658 299.917 601.99 295.397 596.874 294.333L565.874 287.885C562.082 287.096 558.981 284.37 557.705 280.704L501.063 117.954C499.518 113.516 495.344 110.543 490.656 110.543H472.819C468.132 110.543 463.957 113.516 462.412 117.954L405.77 280.704C404.494 284.37 401.393 287.096 397.602 287.885L366.601 294.333C361.485 295.397 357.817 299.917 357.817 305.157V346.054C357.817 346.799 357.891 347.531 358.034 348.24C349.025 352.826 340.44 357.886 332.336 363.375C331.413 347.679 325.533 333.058 314.464 321.957C286.822 294.236 237.289 298.967 203.828 332.524C170.367 366.081 165.65 415.756 193.291 443.477C208.661 458.89 230.799 464.271 253.179 460.241C249.241 466.934 245.154 473.532 240.861 479.976C221.431 509.14 210.451 542.277 210.451 577.415C210.451 663.994 277.113 738.428 372.585 771.194C331.029 803.114 304.23 853.387 304.23 909.938Z""",
)
SVG_TOKEN_RE = re.compile(r"[MmLlHhVvCcZz]|-?\d*\.?\d+(?:[eE][+-]?\d+)?")


class PrintQRRequest(BaseModel):
    url: str
    title: str | None = None
    subtitle: str | None = None
    footer: str | None = None
    include_card: bool = True
    rounded: bool = True
    logo: bool = True


def is_svg_command(token: str) -> bool:
    return len(token) == 1 and token.isalpha()


def cubic_bezier_point(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    u = 1 - t
    return (
        (u**3 * p0[0])
        + (3 * u * u * t * p1[0])
        + (3 * u * t * t * p2[0])
        + (t**3 * p3[0]),
        (u**3 * p0[1])
        + (3 * u * u * t * p1[1])
        + (3 * u * t * t * p2[1])
        + (t**3 * p3[1]),
    )


@lru_cache(maxsize=8)
def parse_svg_path(path: str) -> tuple[tuple[tuple[float, float], ...], ...]:
    tokens = SVG_TOKEN_RE.findall(path)
    paths: list[list[tuple[float, float]]] = []
    points: list[tuple[float, float]] = []
    index = 0
    command: str | None = None
    current = (0.0, 0.0)
    start = (0.0, 0.0)

    def read_pair() -> tuple[float, float]:
        nonlocal index
        x = float(tokens[index])
        y = float(tokens[index + 1])
        index += 2
        return x, y

    while index < len(tokens):
        if is_svg_command(tokens[index]):
            command = tokens[index]
            index += 1
        if command is None:
            raise ValueError("SVG path data is missing a command")

        absolute = command.isupper()
        op = command.upper()

        if op == "Z":
            if points:
                points.append(start)
                paths.append(points)
                points = []
            current = start
            continue

        if op == "M":
            point = read_pair()
            if not absolute:
                point = (current[0] + point[0], current[1] + point[1])
            if points:
                paths.append(points)
            current = point
            start = point
            points = [point]
            command = "L" if absolute else "l"
            continue

        if op == "L":
            while index < len(tokens) and not is_svg_command(tokens[index]):
                point = read_pair()
                if not absolute:
                    point = (current[0] + point[0], current[1] + point[1])
                points.append(point)
                current = point
            continue

        if op == "H":
            while index < len(tokens) and not is_svg_command(tokens[index]):
                x = float(tokens[index])
                index += 1
                if not absolute:
                    x += current[0]
                current = (x, current[1])
                points.append(current)
            continue

        if op == "V":
            while index < len(tokens) and not is_svg_command(tokens[index]):
                y = float(tokens[index])
                index += 1
                if not absolute:
                    y += current[1]
                current = (current[0], y)
                points.append(current)
            continue

        if op == "C":
            while index < len(tokens) and not is_svg_command(tokens[index]):
                c1 = read_pair()
                c2 = read_pair()
                end = read_pair()
                if not absolute:
                    c1 = (current[0] + c1[0], current[1] + c1[1])
                    c2 = (current[0] + c2[0], current[1] + c2[1])
                    end = (current[0] + end[0], current[1] + end[1])

                for step in range(1, 25):
                    points.append(
                        cubic_bezier_point(current, c1, c2, end, step / 24)
                    )
                current = end
            continue

        raise ValueError(f"Unsupported SVG path command: {command}")

    if points:
        paths.append(points)

    return tuple(tuple(path_points) for path_points in paths)


@lru_cache(maxsize=8)
def render_logo(size: int) -> Image.Image:
    supersample = 4
    canvas_size = size * supersample
    view_width, view_height = LOGO_VIEWBOX
    scale = min(canvas_size / view_width, canvas_size / view_height) * 0.86
    x_offset = (canvas_size - view_width * scale) / 2
    y_offset = (canvas_size - view_height * scale) / 2

    image = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for path in LOGO_PATHS:
        for subpath in parse_svg_path(path):
            points = [
                (x * scale + x_offset, y * scale + y_offset) for x, y in subpath
            ]
            draw.polygon(points, fill=LOGO_FILL)

    resample = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
    return image.resize((size, size), resample)


def add_center_logo(qr_img: Image.Image) -> Image.Image:
    image = qr_img.convert("RGBA")
    badge_size = max(96, int(min(image.size) * 0.24))
    logo_size = int(badge_size * 0.72)
    badge = Image.new("RGBA", (badge_size, badge_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(badge)
    draw.rounded_rectangle(
        (0, 0, badge_size - 1, badge_size - 1),
        radius=badge_size // 4,
        fill=(255, 255, 255, 255),
        outline=(229, 231, 235, 255),
        width=max(2, badge_size // 48),
    )

    logo = render_logo(logo_size)
    logo_offset = ((badge_size - logo_size) // 2, (badge_size - logo_size) // 2)
    badge.alpha_composite(logo, logo_offset)

    offset = ((image.width - badge_size) // 2, (image.height - badge_size) // 2)
    image.alpha_composite(badge, offset)
    return image.convert("RGB")


def load_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    font_name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(font_name, size)
    except OSError:
        return ImageFont.load_default()


def draw_centered_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    *,
    font: ImageFont.ImageFont,
    fill: tuple[int, int, int],
    max_width: int,
    y: int,
    canvas_width: int,
    line_spacing: int,
) -> int:
    lines: list[str] = []
    for paragraph in text.splitlines():
        words = paragraph.split()
        if not words:
            lines.append("")
            continue

        line = words[0]
        for word in words[1:]:
            candidate = f"{line} {word}"
            if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
                line = candidate
            else:
                lines.append(line)
                line = word
        lines.append(line)

    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        x = (canvas_width - text_width) // 2
        draw.text((x, y), line, font=font, fill=fill)
        y += text_height + line_spacing

    return y


def make_qr_image(url: str, *, rounded: bool, logo: bool) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=(
            qrcode.constants.ERROR_CORRECT_H
            if rounded or logo
            else qrcode.constants.ERROR_CORRECT_M
        ),
        box_size=20,
        border=4,
    )
    qr.add_data(url)
    qr.make(fit=True)

    if rounded:
        img = qr.make_image(
            image_factory=StyledPilImage,
            module_drawer=RoundedModuleDrawer(radius_ratio=0.8),
            color_mask=SolidFillColorMask(
                front_color=(17, 24, 39),
                back_color=(255, 255, 255),
            ),
        ).convert("RGB")
    else:
        img = qr.make_image(fill_color="black", back_color="white").convert("RGB")

    if logo:
        img = add_center_logo(img)

    return img


def make_qr_card(
    qr_img: Image.Image,
    *,
    title: str | None,
    subtitle: str | None,
    footer: str | None,
) -> Image.Image:
    padding = 18
    max_width = qr_img.width + padding * 2
    content_width = max_width - padding * 2

    title_font = load_font(42, bold=True)
    subtitle_font = load_font(25)
    footer_font = load_font(20)

    measure = ImageDraw.Draw(Image.new("RGB", (max_width, 1)))
    y = padding
    if title:
        y = draw_centered_text(
            measure,
            title,
            font=title_font,
            fill=(17, 24, 39),
            max_width=content_width,
            y=y,
            canvas_width=max_width,
            line_spacing=8,
        )
        y += 16
    if subtitle:
        y = draw_centered_text(
            measure,
            subtitle,
            font=subtitle_font,
            fill=(75, 85, 99),
            max_width=content_width,
            y=y,
            canvas_width=max_width,
            line_spacing=7,
        )
        y += 34

    qr_y = y
    y += qr_img.height
    if footer:
        y += 24
        y = draw_centered_text(
            measure,
            footer,
            font=footer_font,
            fill=(107, 114, 128),
            max_width=content_width,
            y=y,
            canvas_width=max_width,
            line_spacing=6,
        )
    y += padding

    card = Image.new("RGB", (max_width, y), (255, 255, 255))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle(
        (6, 6, max_width - 6, y - 6),
        radius=22,
        fill=(255, 255, 255),
        outline=(17, 24, 39),
        width=3,
    )

    y = padding
    if title:
        y = draw_centered_text(
            draw,
            title,
            font=title_font,
            fill=(17, 24, 39),
            max_width=content_width,
            y=y,
            canvas_width=max_width,
            line_spacing=8,
        )
        y += 16
    if subtitle:
        y = draw_centered_text(
            draw,
            subtitle,
            font=subtitle_font,
            fill=(75, 85, 99),
            max_width=content_width,
            y=y,
            canvas_width=max_width,
            line_spacing=7,
        )
        y += 34

    qr_x = (max_width - qr_img.width) // 2
    card.paste(qr_img, (qr_x, y))
    y += qr_img.height

    if footer:
        y += 24
        draw_centered_text(
            draw,
            footer,
            font=footer_font,
            fill=(107, 114, 128),
            max_width=content_width,
            y=y,
            canvas_width=max_width,
            line_spacing=6,
        )

    return card


def make_qr_png(
    url: str,
    *,
    title: str | None = None,
    subtitle: str | None = None,
    footer: str | None = None,
    include_card: bool = True,
    rounded: bool = True,
    logo: bool = True,
) -> bytes:
    img = make_qr_image(url, rounded=rounded, logo=logo)
    if include_card:
        img = make_qr_card(img, title=title, subtitle=subtitle, footer=footer)

    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_qr_png_from_request(body: PrintQRRequest) -> bytes:
    return make_qr_png(
        body.url,
        title=body.title,
        subtitle=body.subtitle,
        footer=body.footer,
        include_card=body.include_card,
        rounded=body.rounded,
        logo=body.logo,
    )


@app.post("/qr")
async def qr_preview(body: PrintQRRequest):
    return Response(
        content=make_qr_png_from_request(body),
        media_type="image/png",
    )


@app.post("/printer")
async def printer_ingest(body: PrintQRRequest):
    try:
        png_bytes = make_qr_png_from_request(body)
    except Exception as exc:
        logger.exception("Failed to generate QR PNG for %s", body.url)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate QR PNG: {type(exc).__name__}",
        ) from exc

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                INTERNAL_PRINT_URL,
                files={"file": ("qrcode.png", png_bytes, "image/png")},
            )
    except httpx.RequestError as exc:
        logger.exception("Printer service unavailable at %s", INTERNAL_PRINT_URL)
        raise HTTPException(
            status_code=502,
            detail=f"Printer service unavailable: {type(exc).__name__}",
        ) from exc

    if resp.status_code >= 400:
        logger.error(
            "Printer service failed with status %s: %s",
            resp.status_code,
            resp.text[:500],
        )
        raise HTTPException(
            status_code=502,
            detail={
                "message": "Printer service failed",
                "upstream_status": resp.status_code,
                "upstream_body": resp.text[:500],
            },
        )

    return {"ok": True, "printed_url": body.url, "png_bytes": len(png_bytes)}
