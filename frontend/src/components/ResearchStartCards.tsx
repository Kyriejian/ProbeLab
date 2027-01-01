import React from 'react';
import { ArrowRight, BookOpen, FileCheck2, FlaskConical, Lightbulb } from 'lucide-react';
import type { CanonicalModeId } from '../workflowModes';

interface ResearchStartCardsProps {
  onPick: (mode: CanonicalModeId, prompt: string) => void;
  onOpenLibrary?: () => void;
  onOpenGaps?: () => void;
  onOpenReplication?: () => void;
  onOpenPaper?: () => void;
  disabled?: boolean;
}

interface StartCard {
  id: CanonicalModeId;
  title: string;
  description: string;
  icon: React.ReactNode;
  prompt: string;
  actionLabel: string;
  actionTestId: string;
}

const START_CARDS: StartCard[] = [
  {
    id: 'literature_research',
    title: '文献深研与综述',
    description: '梳理领域脉络与代表性工作，产出带出处的综述要点',
    icon: <BookOpen className="h-[15px] w-[15px]" strokeWidth={1.75} />,
    prompt:
      '请围绕以下主题开展文献深研：先梳理近五年的代表性工作与主要技术路线，再对比关键方法、数据集与结论，并给出带出处的综述要点与研究启示。\n\n研究主题：',
    actionLabel: '先建项目文献库',
    actionTestId: 'research-start-open-library',
  },
  {
    id: 'gap_hypothesis',
    title: '创新点与空白查新',
    description: '定位尚未解决的研究空白，提炼可验证的创新假设',
    icon: <Lightbulb className="h-[15px] w-[15px]" strokeWidth={1.75} />,
    prompt:
      '请针对以下方向做创新点与空白查新：检索相近工作，指出尚未解决的空白与局限，提出 2–3 条可验证的创新假设，并说明查新要点与潜在风险。\n\n研究方向：',
    actionLabel: '进入空白与创新查新',
    actionTestId: 'research-start-open-gaps',
  },
  {
    id: 'data_experiment',
    title: '实验数据与表征分析',
    description: '检查数据质量，提供统计分析、表征解读与绘图建议',
    icon: <FlaskConical className="h-[15px] w-[15px]" strokeWidth={1.75} />,
    prompt:
      '请协助分析以下实验数据或表征结果：先检查数据质量与缺失，再给出合适的统计分析方法或表征解读，说明可复现的处理步骤与图表建议。\n\n数据 / 表征说明：',
    actionLabel: '打开数据与复现',
    actionTestId: 'research-start-open-replication',
  },
  {
    id: 'verify_manuscript',
    title: '复现核验与论文核查',
    description: '复现论文关键结果，核查数据、图表与引用的一致性',
    icon: <FileCheck2 className="h-[15px] w-[15px]" strokeWidth={1.75} />,
    prompt:
      '请对以下论文或手稿开展复现核验与论文核查：梳理核心方法与实验设置，列出可复现的关键结果与指标，核查数据、图表与引用的一致性，并给出审稿级核验意见。\n\n论文 / 手稿：',
    actionLabel: '打开论文工坊',
    actionTestId: 'research-start-open-paper',
  },
];

export const ResearchStartCards: React.FC<ResearchStartCardsProps> = ({
  onPick,
  onOpenLibrary,
  onOpenGaps,
  onOpenReplication,
  onOpenPaper,
  disabled = false,
}) => {
  const actionHandlers: Record<CanonicalModeId, (() => void) | undefined> = {
    auto: undefined,
    literature_research: onOpenLibrary,
    gap_hypothesis: onOpenGaps,
    data_experiment: onOpenReplication,
    verify_manuscript: onOpenPaper,
  };

  return (
    <div
      data-testid="research-start-cards"
      className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 w-full"
      aria-label="科研任务快速开始"
    >
      {START_CARDS.map((card) => {
        const secondaryAction = actionHandlers[card.id];
        return (
          <div
            key={card.id}
            data-testid={`research-start-card-${card.id}`}
            className="dl-card rounded-2xl px-3.5 py-3 text-left transition hover:border-[var(--dl-border-strong)] flex flex-col justify-between"
          >
            <button
              type="button"
              disabled={disabled}
              onClick={() => onPick(card.id, card.prompt)}
              className="flex-1 text-left disabled:opacity-50 disabled:cursor-not-allowed w-full"
            >
              <span className="flex items-center gap-2 min-w-0">
                <span className="shrink-0 flex items-center" style={{ color: 'var(--dl-text-secondary)' }}>
                  {card.icon}
                </span>
                <span className="text-[13.5px] font-medium truncate" style={{ color: 'var(--dl-text)' }}>
                  {card.title}
                </span>
              </span>
              <span className="block mt-1 text-[12px] leading-relaxed" style={{ color: 'var(--dl-text-muted)' }}>
                {card.description}
              </span>
            </button>
            {secondaryAction && (
              <div
                className="mt-2 pt-1.5 border-t flex items-center"
                style={{ borderColor: 'var(--dl-border-soft)' }}
              >
                <button
                  type="button"
                  data-testid={card.actionTestId}
                  onClick={(e) => {
                    e.stopPropagation();
                    secondaryAction();
                  }}
                  className="inline-flex items-center gap-1 text-[12px] font-medium rounded px-1 py-0.5 transition hover:bg-[var(--dl-hover)]"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  <span>{card.actionLabel}</span>
                  <ArrowRight className="h-3 w-3" />
                </button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
};
