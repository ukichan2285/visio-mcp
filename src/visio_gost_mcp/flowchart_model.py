"""
Pydantic-модели спецификации блок-схемы.

Содержит ``FlowchartSpec`` — полное описание диаграммы для последующей
раскладки и отправки в Windows VM Visio Bridge.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator, model_validator

from .gost_geometry import supported_kinds


class Node(BaseModel):
    """
    Узел блок-схемы по ГОСТ 19.701-90.

    Поля ``x_mm`` / ``y_mm`` задают полный ручной override позиции.
    Поля ``width_mm`` / ``height_mm`` позволяют переопределить размер.
    Если ``rank`` задан, он фиксирует слой и доминирует над вычисленным.
    """

    id: str = Field(..., min_length=1, description="Уникальный идентификатор узла")
    kind: str = Field(..., description="Вид символа из gost_geometry")
    text: str = Field(default="", description="Текст внутри узла")
    rank: int | None = Field(default=None, description="Ручной ранг (слой)")
    x_mm: float | None = Field(default=None, description="Ручная координата X, мм")
    y_mm: float | None = Field(default=None, description="Ручная координата Y, мм")
    width_mm: float | None = Field(default=None, description="Переопределение ширины, мм")
    height_mm: float | None = Field(default=None, description="Переопределение высоты, мм")

    @field_validator("kind")
    @classmethod
    def _kind_known(cls, value: str) -> str:
        if value not in supported_kinds():
            raise ValueError(
                f"Неизвестный вид узла '{value}'. Допустимо: {', '.join(supported_kinds())}."
            )
        return value

    @field_validator("width_mm", "height_mm")
    @classmethod
    def _positive_size(cls, value: float | None) -> float | None:
        if value is not None and value <= 0:
            raise ValueError("Размер узла должен быть положительным числом")
        return value


class Edge(BaseModel):
    """Ребро блок-схемы (линия потока)."""

    source: str = Field(..., min_length=1, description="ID исходного узла")
    target: str = Field(..., min_length=1, description="ID целевого узла")
    label: str = Field(default="", description="Подпись у линии")
    style: str = Field(default="solid", description="Стиль линии: solid или dashed")
    two_way: bool = Field(default=False, description="Двунаправленная связь")
    #: Явный ортогональный маршрут в миллиметрах от левого верхнего угла листа.
    #: Если задан, коннектор Visio не используется: рисуются отрезки по точкам,
    #: а стрелка ставится на последнем. Это единственный способ получить
    #: предсказуемые обводы и подписи, не лежащие на линии.
    path: list[list[float]] | None = Field(
        default=None,
        description="Точки маршрута [[x_mm, y_mm], ...] от левого верхнего угла листа",
    )
    #: Центр подписи (мм). Подпись рисуется на белой подложке поверх линии.
    label_at: list[float] | None = Field(
        default=None, description="Центр подписи [x_mm, y_mm]"
    )
    label_w_mm: float = Field(default=8.6, gt=0, description="Ширина плашки подписи, мм")
    label_h_mm: float = Field(default=4.6, gt=0, description="Высота плашки подписи, мм")
    #: Ставить ли стрелку на конце маршрута (для слияний — False).
    arrow: bool = Field(default=True, description="Стрелка на конце маршрута")

    @field_validator("style")
    @classmethod
    def _style_known(cls, value: str) -> str:
        if value not in {"solid", "dashed"}:
            raise ValueError("style должен быть 'solid' или 'dashed'")
        return value

    @field_validator("path")
    @classmethod
    def _path_shape(cls, value: list[list[float]] | None) -> list[list[float]] | None:
        if value is None:
            return None
        if len(value) < 2:
            raise ValueError("path должен содержать хотя бы две точки")
        for point in value:
            if len(point) != 2:
                raise ValueError("каждая точка path задаётся парой [x_mm, y_mm]")
        return value

    @field_validator("label_at")
    @classmethod
    def _label_at_shape(cls, value: list[float] | None) -> list[float] | None:
        if value is not None and len(value) != 2:
            raise ValueError("label_at задаётся парой [x_mm, y_mm]")
        return value


class FlowchartSpec(BaseModel):
    """
    Спецификация блок-схемы.

    Параметры страницы и сетки задают контекст для автоматической раскладки.
    """

    nodes: list[Node] = Field(default_factory=list, description="Узлы блок-схемы")
    edges: list[Edge] = Field(default_factory=list, description="Рёбра блок-схемы")
    module_mm: float = Field(default=15.0, ge=5.0, le=40.0, description="Модуль символа a, мм")
    direction: str = Field(default="tb", description="Направление раскладки: tb или lr")
    page_format: str = Field(default="a4", description="Формат страницы: a4 или a3")
    orientation: str = Field(default="portrait", description="Ориентация: portrait или landscape")
    font_size_pt: float = Field(default=12.0, ge=8.0, le=16.0, description="Размер шрифта, пт")
    #: Гарнитура подписей и текстов блоков. None — шрифт Visio по умолчанию.
    font_name: str | None = Field(
        default="Times New Roman", description="Гарнитура (по умолчанию Times New Roman)"
    )

    @field_validator("direction")
    @classmethod
    def _direction_known(cls, value: str) -> str:
        if value not in {"tb", "lr"}:
            raise ValueError("direction должен быть 'tb' или 'lr'")
        return value

    @field_validator("page_format")
    @classmethod
    def _page_format_known(cls, value: str) -> str:
        if value not in {"a4", "a3"}:
            raise ValueError("page_format должен быть 'a4' или 'a3'")
        return value

    @field_validator("orientation")
    @classmethod
    def _orientation_known(cls, value: str) -> str:
        if value not in {"portrait", "landscape"}:
            raise ValueError("orientation должен быть 'portrait' или 'landscape'")
        return value

    @model_validator(mode="after")
    def _check_references_and_ids(self) -> "FlowchartSpec":
        node_ids = [n.id for n in self.nodes]
        duplicates = {nid for nid in node_ids if node_ids.count(nid) > 1}
        if duplicates:
            raise ValueError(f"Идентификаторы узлов дублируются: {sorted(duplicates)}")

        node_set = set(node_ids)
        for edge in self.edges:
            if edge.source not in node_set:
                raise ValueError(f"Ребро ссылается на несуществующий узел '{edge.source}'")
            if edge.target not in node_set:
                raise ValueError(f"Ребро ссылается на несуществующий узел '{edge.target}'")
        return self

    def node_dict(self) -> dict[str, Node]:
        """Возвращает узлы в виде словаря id -> Node."""
        return {n.id: n for n in self.nodes}
