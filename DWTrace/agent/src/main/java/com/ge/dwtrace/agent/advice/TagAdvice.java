package com.ge.dwtrace.agent.advice;

import com.ge.dwtrace.agent.rt.Trace;

import net.bytebuddy.asm.Advice;
import net.bytebuddy.implementation.bytecode.assign.Assigner;

/**
 * Code inlined into the four translator-element read methods of TranslatedDicomDataProducer. Each method has a cache; the entry
 * advice reports whether the element was already cached so only the first resolution becomes an event.
 */
public final class TagAdvice {

	private TagAdvice() {
	}

	/** getElement(String elemName, List images) */
	public static final class Element {
		@Advice.OnMethodEnter(suppress = Throwable.class)
		public static boolean enter(@Advice.This Object self, @Advice.Argument(0) String name) {
			return Trace.tagEnter(self, "cacheElementRef", name);
		}

		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.This Object self, @Advice.Enter boolean cached, @Advice.Argument(0) String name,
				@Advice.Return(readOnly = true, typing = Assigner.Typing.DYNAMIC) Object ret, @Advice.Thrown Throwable thrown) {
			Trace.tagExit(self, cached, name, "element", null, ret, thrown);
		}
	}

	/** getElement(String elemName, String refElemName, String refValue, List images), private */
	public static final class Reference {
		@Advice.OnMethodEnter(suppress = Throwable.class)
		public static boolean enter(@Advice.This Object self, @Advice.Argument(0) String name,
				@Advice.Argument(2) String refValue) {
			return Trace.tagEnter(self, "cacheElementRef", name + "|" + refValue);
		}

		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.This Object self, @Advice.Enter boolean cached, @Advice.Argument(0) String name,
				@Advice.Argument(1) String refElemName,
				@Advice.Return(readOnly = true, typing = Assigner.Typing.DYNAMIC) Object ret, @Advice.Thrown Throwable thrown) {
			Trace.tagExit(self, cached, name, "reference", refElemName, ret, thrown);
		}
	}

	/** getElementsIteration(String elemName, String refValue, List images) */
	public static final class Iteration {
		@Advice.OnMethodEnter(suppress = Throwable.class)
		public static boolean enter(@Advice.This Object self, @Advice.Argument(0) String name,
				@Advice.Argument(1) String refValue) {
			return Trace.tagEnter(self, "cacheElements", name + "|" + refValue);
		}

		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.This Object self, @Advice.Enter boolean cached, @Advice.Argument(0) String name,
				@Advice.Return(readOnly = true, typing = Assigner.Typing.DYNAMIC) Object ret, @Advice.Thrown Throwable thrown) {
			Trace.tagExit(self, cached, name, "iteration", null, ret, thrown);
		}
	}

	/** getElements(String elemName, List images) */
	public static final class Elements {
		@Advice.OnMethodEnter(suppress = Throwable.class)
		public static boolean enter(@Advice.This Object self, @Advice.Argument(0) String name) {
			return Trace.tagEnter(self, "cacheElements", name);
		}

		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.This Object self, @Advice.Enter boolean cached, @Advice.Argument(0) String name,
				@Advice.Return(readOnly = true, typing = Assigner.Typing.DYNAMIC) Object ret, @Advice.Thrown Throwable thrown) {
			Trace.tagExit(self, cached, name, "elements", null, ret, thrown);
		}
	}
}
