package com.zhixue.diagnosis.dto;

import jakarta.validation.Validation;
import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.util.List;
import java.util.Locale;

import static org.junit.jupiter.api.Assertions.*;

class RequestPropertyTest {
    @Test
    void confirmationAndDraftAllowExactlyTheDeclaredCausesButOnlyDraftAllowsNull() {
        try (var factory = Validation.buildDefaultValidatorFactory()) {
            var validator = factory.getValidator();
            for (String key : List.of("CONCEPT_CONFUSION", "METHOD_MISSING", "STEP_OMISSION",
                    "CALCULATION_ERROR", "BOUNDARY_ERROR", "UNCLASSIFIED")) {
                for (String value : new String[]{null, key, key.toLowerCase(Locale.ROOT),
                        key + " ", key.substring(1), "UNKNOWN", "", "OTHER"}) {
                    var confirm = new ConfirmRequest();
                    confirm.setKpId("K");
                    confirm.setErrorType(value);
                    var draft = new ErrorRecordCreate(1L, "token", "Q", "K", null, null, null, null, value, null);
                    var explanation = new ExplainRequest();
                    explanation.setLogId("L");
                    explanation.setKpId("K");
                    explanation.setErrorType(value);
                    assertEquals(key.equals(value), validator.validate(explanation).isEmpty(), value);
                    assertEquals(key.equals(value), validator.validate(confirm).isEmpty(), value);
                    assertEquals(value == null || key.equals(value), validator.validate(draft).isEmpty(), value);
                }
            }
        }
    }

    @Test
    void everyDraftLimitAcceptsTheBoundaryAndRejectsOnlyTheOverflowingField() {
        String[] fields = {"clientToken", "qId", "kpId", "imageUrl", "ocrText", "correctedText", "studentNote"};
        int[] widths = {64, 20, 20, 300, 8000, 3000, 500};
        try (var factory = Validation.buildDefaultValidatorFactory()) {
            var validator = factory.getValidator();
            for (int i = 0; i < fields.length; i++) {
                for (int d = -1; d <= 2; d++) {
                    String[] v = {"token", "Q", "K", null, null, null, null};
                    v[i] = "甲".repeat(widths[i] + d);
                    var draft = new ErrorRecordCreate(1L, v[0], v[1], v[2], v[3], v[4], v[5], null, null, v[6]);
                    var errors = validator.validate(draft);
                    assertEquals(d > 0 ? 1 : 0, errors.size(), fields[i]);
                    if (d > 0) assertEquals(fields[i], errors.iterator().next().getPropertyPath().toString());
                }
            }
        }
    }

    @Test
    void courseConfidenceTokenAndCostRejectOutOfRangeValuesIndependently() {
        try (var factory = Validation.buildDefaultValidatorFactory()) {
            var validator = factory.getValidator();
            for (long course : new long[]{-1, 0, 1, Long.MAX_VALUE}) {
                for (int n : new int[]{-1, 0, 1, 9999, 10000, 10001}) {
                    for (String token : List.of("", "\n", "ok", "x".repeat(64), "x".repeat(65))) {
                        var draft = new ErrorRecordCreate(course, token, null, null, null, null, null,
                                BigDecimal.valueOf(n, 4), null, null);
                        boolean valid = course > 0 && n >= 0 && n <= 10000 && !token.isBlank() && token.length() <= 64;
                        assertEquals(valid, validator.validate(draft).isEmpty(), course + "/" + n + "/" + token);
                    }
                }
            }
            for (int cost : new int[]{-1, 0, 1, 86399, 86400, 86401}) {
                for (int size : new int[]{0, 1, 64, 65}) {
                    var req = new PracticeCreateRequest("Q", "K", false, "A", null, cost, "s".repeat(size),
                            "SELF", null, "t".repeat(size));
                    assertEquals(cost >= 0 && cost <= 86400 && size >= 1 && size <= 64,
                            validator.validate(req).isEmpty(), cost + "/" + size);
                }
            }
        }
    }
}
