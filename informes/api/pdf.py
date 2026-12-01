from io import BytesIO
from pathlib import Path

from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

COLOR_DORADO = colors.HexColor('#b08d45')
COLOR_OSCURO = colors.HexColor('#161515')
COLOR_TEXTO = colors.HexColor('#2e2b27')
COLOR_BORDE = colors.HexColor('#c9c4b8')
COLOR_SUAVE = colors.HexColor('#f7f5f0')

ANCHOS_RELATIVOS = {
    'ventas': (1.0, 0.65, 1.45, 1.3, 2.7, 0.9, 0.9, 1.0, 1.0, 0.85),
    'caja': (1.1, 0.65, 1.35, 1.0, 2.5, 0.9, 1.0, 1.0),
    'inventario': (1.0, 0.85, 2.2, 0.8, 1.0, 1.0, 1.2),
    'asistencia': (0.9, 1.7, 0.9, 0.75, 0.75, 1.0, 2.0, 0.8),
    'liquidaciones': (1.6, 2.0, 1.0, 1.1, 0.9, 1.0),
}


def _logo():
    ruta = (
        Path(settings.BASE_DIR) / 'static' / 'informes' / 'logo-barber.png'
    )
    if not ruta.exists():
        return None
    try:
        from PIL import Image as PILImage

        with PILImage.open(ruta) as imagen:
            ancho, alto = imagen.size
        if not ancho:
            return None
        alto_mm = 26 * (alto / ancho)
        return Image(
            str(ruta), width=26 * mm, height=alto_mm * mm, mask='auto'
        )
    except Exception:
        return None


def _anchos(columnas, ancho_disponible, tipo):
    pesos = list(ANCHOS_RELATIVOS.get(tipo, [1] * len(columnas)))
    if len(pesos) != len(columnas):
        pesos = [1] * len(columnas)
    total = sum(pesos)
    return [ancho_disponible * peso / total for peso in pesos]


def _fecha_corta(iso):
    partes = str(iso or '').split('-')
    if len(partes) != 3:
        return str(iso or '')
    return f'{partes[2]}/{partes[1]}/{partes[0]}'


def _metodo_texto(informe):
    if informe.get('tipo') not in ('ventas', 'caja'):
        return ''
    metodo = informe.get('metodo_pago', 'todos')
    return 'Todos' if metodo == 'todos' else (
        'Efectivo' if metodo == 'efectivo' else 'Transferencia'
    )


def generar_pdf(informe):
    buffer = BytesIO()
    pagina = landscape(A4)
    documento = SimpleDocTemplate(
        buffer,
        pagesize=pagina,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=16 * mm,
        title=f"Informe de {informe['titulo']}",
        author='Barbería Clase A',
    )

    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle(
        'TituloInforme',
        parent=estilos['Title'],
        fontName='Helvetica-Bold',
        fontSize=16,
        leading=19,
        textColor=COLOR_OSCURO,
        alignment=0,
        spaceAfter=3,
    )
    subtitulo = ParagraphStyle(
        'SubtituloInforme',
        parent=estilos['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=11,
        textColor=COLOR_TEXTO,
    )
    encabezado_tabla = ParagraphStyle(
        'EncabezadoTabla',
        parent=estilos['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7,
        leading=8.5,
        textColor=colors.white,
    )
    celda = ParagraphStyle(
        'CeldaInforme',
        parent=estilos['Normal'],
        fontName='Helvetica',
        fontSize=6.6,
        leading=8,
        textColor=COLOR_TEXTO,
    )
    resumen_etiqueta = ParagraphStyle(
        'ResumenEtiqueta',
        parent=estilos['Normal'],
        fontName='Helvetica',
        fontSize=6.5,
        leading=8,
        textColor=colors.HexColor('#6b655b'),
    )
    resumen_valor = ParagraphStyle(
        'ResumenValor',
        parent=estilos['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=11,
        textColor=COLOR_OSCURO,
    )

    historia = []
    logo = _logo()
    metodo = _metodo_texto(informe)
    datos_cabecera = (
        f"Período: {_fecha_corta(informe['desde'])} al "
        f"{_fecha_corta(informe['hasta'])}"
    )
    if metodo:
        datos_cabecera += f" · Método de pago: {metodo}"
    datos_cabecera += f" · Generado: {informe.get('generado_en', '')}"

    texto_titulo = [
        Paragraph(f"Informe de {informe['titulo']}", titulo),
        Paragraph(datos_cabecera, subtitulo),
    ]
    if logo is not None:
        cabecera = Table(
            [[logo, texto_titulo]],
            colWidths=[32 * mm, documento.width - 32 * mm],
        )
    else:
        cabecera = Table(
            [[Paragraph('Barbería Clase A', subtitulo), texto_titulo]],
            colWidths=[32 * mm, documento.width - 32 * mm],
        )
    cabecera.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    historia.append(cabecera)
    historia.append(Spacer(1, 4 * mm))

    resumen = informe.get('resumen') or []
    if resumen:
        celdas = []
        fila = []
        for item in resumen:
            fila.append([
                Paragraph(str(item.get('label', '')), resumen_etiqueta),
                Paragraph(str(item.get('value', '')), resumen_valor),
            ])
            if len(fila) == 4:
                celdas.append(fila)
                fila = []
        if fila:
            while len(fila) < 4:
                fila.append('')
            celdas.append(fila)

        tabla_resumen = Table(
            celdas,
            colWidths=[documento.width / 4] * 4,
        )
        tabla_resumen.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), COLOR_SUAVE),
            ('BOX', (0, 0), (-1, -1), 0.4, COLOR_BORDE),
            ('INNERGRID', (0, 0), (-1, -1), 0.4, COLOR_BORDE),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ]))
        historia.append(tabla_resumen)
        historia.append(Spacer(1, 5 * mm))

    columnas = informe.get('columnas') or []
    filas = informe.get('filas') or []
    if filas:
        datos = [[
            Paragraph(str(columna.get('label', '')), encabezado_tabla)
            for columna in columnas
        ]]
        for fila in filas:
            datos.append([
                Paragraph(str(fila.get(columna.get('key'), '') or '—'), celda)
                for columna in columnas
            ])

        tabla = LongTable(
            datos,
            colWidths=_anchos(columnas, documento.width, informe.get('tipo')),
            repeatRows=1,
        )
        tabla.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_OSCURO),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('GRID', (0, 0), (-1, -1), 0.25, COLOR_BORDE),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, COLOR_SUAVE]),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        historia.append(tabla)
    else:
        historia.append(Paragraph(
            'Sin registros para el período seleccionado.',
            subtitulo,
        ))

    def pie(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7)
        canvas.setFillColor(colors.HexColor('#77736b'))
        canvas.drawString(
            12 * mm,
            7 * mm,
            'Barbería Clase A · Informe generado por el sistema',
        )
        canvas.drawRightString(
            doc.pagesize[0] - 12 * mm,
            7 * mm,
            f'Página {doc.page}',
        )
        canvas.restoreState()

    documento.build(historia, onFirstPage=pie, onLaterPages=pie)
    return buffer.getvalue()
