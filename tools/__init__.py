import storage
from tools.base import Tool, ToolResult
from tools.class_activities import ClassActivitiesTool
from tools.curriculum_planner import CurriculumPlannerTool
from tools.data_cleaner import DataCleanerTool
from tools.doc_convert import DocConvertTool
from tools.exam_builder import ExamBuilderTool
from tools.grade_calculator import GradeCalculatorTool
from tools.images_pdf import ImagesPdfTool
from tools.lesson_builder import LessonBuilderTool
from tools.pdf_ocr import PdfOcrTool
from tools.pdf_sign import PdfSignTool
from tools.pdf_splitter import PdfSplitterTool
from tools.slides_template import SlidesTemplateTool
from tools.pdf_tools import all_tools as pdf_toolbox
from tools.study_planner import StudyPlannerTool
from tools.study_timer import StudyTimerTool
from tools.trainer_schedule import TrainerScheduleTool
from tools.waiting_class import WaitingClassTool
from tools.robot_maze import RobotMazeTool

REGISTRY: dict[str, Tool] = {t.id: t for t in (TrainerScheduleTool(), LessonBuilderTool(), CurriculumPlannerTool(), ClassActivitiesTool(),
                                     DataCleanerTool(), GradeCalculatorTool(), StudyTimerTool(),
                                     StudyPlannerTool(), PdfOcrTool(), PdfSplitterTool(), DocConvertTool(),
                                     ImagesPdfTool(), *pdf_toolbox(), PdfSignTool(), ExamBuilderTool(), SlidesTemplateTool(), WaitingClassTool(), RobotMazeTool())}


def enabled_tools() -> list[Tool]:
    disabled = set(storage.load_settings()["disabled_tools"])
    return [t for t in REGISTRY.values() if t.id not in disabled]


def get_enabled(tool_id: str) -> Tool | None:
    return next((t for t in enabled_tools() if t.id == tool_id), None)


__all__ = ["REGISTRY", "Tool", "ToolResult", "enabled_tools", "get_enabled"]
