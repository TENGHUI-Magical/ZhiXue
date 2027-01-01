package com.zhixue.diagnosis.service;

import com.zhixue.course.entity.QuestionBank;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import tools.jackson.databind.ObjectMapper;

import java.util.HashSet;
import java.util.List;
import java.util.Map;

/** 题干与选项作为同一份讲解依据。答案仅传给输出保护器。 */
record ExplanationQuestion(String text, String answer) {
    private static final Logger LOG = LoggerFactory.getLogger(ExplanationQuestion.class);
    // 与 Python 提示中的题干预算一致，禁止半截选项进入讲解。
    private static final int MAX_TEXT = 1000;

    static ExplanationQuestion of(QuestionBank bank, String text, ObjectMapper mapper) {
        if (bank == null) {
            return new ExplanationQuestion(text, null);
        }
        String stem = bank.getQuestionText();
        String json = bank.getOptionsJson();
        String answer = bank.getAnswerText();
        if (stem == null || stem.isBlank() || text == null || !stem.strip().equals(text.strip())
                || json == null || json.isBlank()) {
            return new ExplanationQuestion(text, answer);
        }
        StringBuilder full = new StringBuilder(text.strip());
        var keys = new HashSet<String>();
        try {
            List<?> items = mapper.readValue(json, List.class);
            if (items == null || items.size() < 2 || items.size() > 8) {
                return new ExplanationQuestion(text, answer);
            }
            for (Object item : items) {
                if (!(item instanceof Map<?, ?> option) || !(option.get("key") instanceof String key)
                        || !key.matches("[A-H]") || !keys.add(key)
                        || !(option.get("text") instanceof String value) || value.isBlank()) {
                    return new ExplanationQuestion(text, answer);
                }
                full.append('\n').append(key).append(". ").append(value.strip());
            }
        } catch (RuntimeException error) {
            LOG.warn("讲解选项格式错误，仅保留原题干 qId={}", bank.getQId());
            return new ExplanationQuestion(text, answer);
        }
        return new ExplanationQuestion(full.length() <= MAX_TEXT ? full.toString() : text, answer);
    }
}
